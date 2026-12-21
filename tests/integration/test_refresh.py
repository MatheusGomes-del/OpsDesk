import asyncio
from datetime import datetime, timedelta, timezone
import os
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.core.config import Settings
from app.db.session import get_db_session
from app.main import create_app
from app.modules.auth import refresh as refresh_service
from app.modules.auth.models import AuthRefreshToken, AuthSession
from app.modules.auth.refresh import create_refresh_token, hash_refresh_token
from app.modules.auth.tokens import validate_access_token
from app.modules.users.models import User

TEST_DATABASE_URL = os.getenv("OPSDESK_TEST_DATABASE_URL")
JWT_SECRET = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set OPSDESK_TEST_DATABASE_URL to an empty, dedicated PostgreSQL database",
)


def migration_config(database_url: str) -> Config:
    configuration = Config("alembic.ini")
    configuration.attributes["database_url"] = database_url
    return configuration


def test_refresh_rotation_reuse_failures_and_concurrency(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert TEST_DATABASE_URL is not None
    configuration = migration_config(TEST_DATABASE_URL)
    settings = Settings(
        app_env="test",
        database_url=TEST_DATABASE_URL,
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    app = create_app(settings)

    async def exercise() -> None:
        active_user = User(
            name="Refresh User", email="refresh@example.test",
            password_hash="test-only-hash",
        )
        inactive_user = User(
            name="Inactive Refresh User", email="inactive-refresh@example.test",
            password_hash="test-only-hash", is_active=False,
        )
        async with app.state.db_session_factory() as db:
            db.add_all([active_user, inactive_user])
            await db.commit()

        factory = app.state.db_session_factory

        async def seed_refresh(user: User, *, expired: bool = False,
                               consumed: bool = False,
                               revoked_session: bool = False) -> tuple[UUID, UUID, str]:
            session = AuthSession(user_id=user.id)
            db_token, record = create_refresh_token(uuid4())
            async with factory() as db:
                db.add(session)
                await db.flush()
                record.session_id = session.id
                if expired:
                    record.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                if consumed:
                    record.consumed_at = datetime.now(timezone.utc)
                if revoked_session:
                    session.revoked_at = datetime.now(timezone.utc)
                    session.revoke_reason = "test"
                db.add(record)
                await db.commit()
            return session.id, record.id, db_token

        async def auth_me(client: AsyncClient, access_token: str):
            return await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {access_token}"},
            )

        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            # Login returns the initial opaque credential as JSON. The database
            # contains only its SHA-256 representation.
            login = await client.post("/api/v1/auth/login", json={
                "email": active_user.email, "password": "not-used-here"
            })
            # The seeded user hash is deliberately not a real password hash;
            # create a normal session/refresh pair for this integration flow.
            assert login.status_code == 401

            session_id, old_id, old_value = await seed_refresh(active_user)
            old_hash = hash_refresh_token(old_value)
            async with factory() as db:
                stored_old = await db.scalar(
                    select(AuthRefreshToken).where(AuthRefreshToken.id == old_id)
                )
            assert stored_old is not None
            assert stored_old.token_hash == old_hash
            assert stored_old.token_hash != old_value
            assert stored_old.expires_at - stored_old.issued_at == timedelta(days=7)

            rotated = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": old_value}
            )
            assert rotated.status_code == 200
            result = rotated.json()
            assert result["expires_in"] == 15 * 60
            assert result["refresh_expires_in"] == 7 * 24 * 60 * 60
            assert result["refresh_token"] != old_value
            claims = validate_access_token(result["access_token"], settings=settings)
            assert claims["sub"] == str(active_user.id)
            assert claims["sid"] == str(session_id)
            assert (await auth_me(client, result["access_token"])).status_code == 200
            async with factory() as db:
                previous = await db.scalar(
                    select(AuthRefreshToken).where(AuthRefreshToken.id == old_id)
                )
                replacement = await db.scalar(
                    select(AuthRefreshToken).where(
                        AuthRefreshToken.token_hash == hash_refresh_token(result["refresh_token"])
                    )
                )
            assert previous is not None and previous.consumed_at is not None
            assert previous.replaced_by_id == replacement.id
            assert replacement is not None and replacement.session_id == session_id
            assert replacement.token_hash != result["refresh_token"]
            assert replacement.expires_at - replacement.issued_at == timedelta(days=7)

            # Reuse revokes the whole family, including the replacement and the
            # access token just returned by the first rotation.
            reused = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": old_value}
            )
            assert reused.status_code == 401
            assert reused.json() == {"detail": "Invalid authentication credentials"}
            async with factory() as db:
                revoked_session = await db.scalar(
                    select(AuthSession).where(AuthSession.id == session_id)
                )
                family = list((await db.scalars(
                    select(AuthRefreshToken).where(AuthRefreshToken.session_id == session_id)
                )).all())
            assert revoked_session is not None
            assert revoked_session.revoked_at is not None
            assert revoked_session.revoke_reason == "refresh_reuse"
            assert family and all(record.revoked_at is not None for record in family)
            assert (await auth_me(client, result["access_token"])).status_code == 401

            guard_session_id, _, _ = await seed_refresh(active_user)
            unknown = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": "x" * 44}
            )
            assert unknown.status_code == 401
            async with factory() as db:
                guard_session = await db.scalar(
                    select(AuthSession).where(AuthSession.id == guard_session_id)
                )
            assert guard_session is not None and guard_session.revoked_at is None
            invalid_unicode = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": "é" * 44}
            )
            assert invalid_unicode.status_code == 401

            expired_session_id, _, expired_value = await seed_refresh(active_user, expired=True)
            expired = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": expired_value}
            )
            assert expired.status_code == 401
            async with factory() as db:
                expired_session = await db.scalar(
                    select(AuthSession).where(AuthSession.id == expired_session_id)
                )
            assert expired_session is not None and expired_session.revoked_at is None

            consumed_session_id, _, consumed_value = await seed_refresh(active_user, consumed=True)
            consumed = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": consumed_value}
            )
            assert consumed.status_code == 401
            async with factory() as db:
                consumed_session = await db.scalar(
                    select(AuthSession).where(AuthSession.id == consumed_session_id)
                )
            assert consumed_session is not None and consumed_session.revoked_at is not None

            _, _, revoked_value = await seed_refresh(active_user, revoked_session=True)
            revoked = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": revoked_value}
            )
            assert revoked.status_code == 401
            _, _, inactive_value = await seed_refresh(inactive_user)
            inactive = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": inactive_value}
            )
            assert inactive.status_code == 401

            # Deleting a session cascades its token row; the presented value is
            # now unknown and cannot identify/revoke any other session.
            missing_session_id, _, missing_session_value = await seed_refresh(active_user)
            async with factory() as db:
                session = await db.get(AuthSession, missing_session_id)
                await db.delete(session)
                await db.commit()
            missing_session = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": missing_session_value}
            )
            assert missing_session.status_code == 401

            # PostgreSQL rejects session-chain INSERT at flush.
            _, _, insert_failure_value = await seed_refresh(active_user)
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text("""
                    CREATE FUNCTION reject_refresh_insert() RETURNS trigger AS $$
                    BEGIN RAISE EXCEPTION 'synthetic refresh insert failure'; END;
                    $$ LANGUAGE plpgsql
                """))
                await connection.execute(text("""
                    CREATE TRIGGER reject_refresh_insert BEFORE INSERT ON auth_refresh_tokens
                    FOR EACH ROW EXECUTE FUNCTION reject_refresh_insert()
                """))
            try:
                failed_insert = await client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": insert_failure_value}
                )
                assert failed_insert.status_code == 500
                async with factory() as db:
                    row = await db.scalar(select(AuthRefreshToken).where(
                        AuthRefreshToken.token_hash == hash_refresh_token(insert_failure_value)
                    ))
                assert row is not None and row.consumed_at is None
            finally:
                async with app.state.db_engine.begin() as connection:
                    await connection.execute(text(
                        "DROP TRIGGER reject_refresh_insert ON auth_refresh_tokens"
                    ))
                    await connection.execute(text("DROP FUNCTION reject_refresh_insert()"))

            # Deferred constraint fails at commit, after JWT signing and flush.
            _, _, commit_failure_value = await seed_refresh(active_user)
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text("""
                    CREATE FUNCTION reject_refresh_commit() RETURNS trigger AS $$
                    BEGIN RAISE EXCEPTION 'synthetic refresh commit failure'; END;
                    $$ LANGUAGE plpgsql
                """))
                await connection.execute(text("""
                    CREATE CONSTRAINT TRIGGER reject_refresh_commit
                    AFTER INSERT ON auth_refresh_tokens DEFERRABLE INITIALLY DEFERRED
                    FOR EACH ROW EXECUTE FUNCTION reject_refresh_commit()
                """))
            try:
                failed_commit = await client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": commit_failure_value}
                )
                assert failed_commit.status_code == 500
                async with factory() as db:
                    row = await db.scalar(select(AuthRefreshToken).where(
                        AuthRefreshToken.token_hash == hash_refresh_token(commit_failure_value)
                    ))
                assert row is not None and row.consumed_at is None
            finally:
                async with app.state.db_engine.begin() as connection:
                    await connection.execute(text(
                        "DROP TRIGGER reject_refresh_commit ON auth_refresh_tokens"
                    ))
                    await connection.execute(text("DROP FUNCTION reject_refresh_commit()"))

            # JWT failure also rolls back consumption and replacement INSERT.
            _, _, jwt_failure_value = await seed_refresh(active_user)

            def fail_jwt(*_args: object, **_kwargs: object) -> str:
                raise RuntimeError("synthetic JWT signing failure")

            monkeypatch.setattr(refresh_service, "issue_access_token", fail_jwt)
            failed_jwt = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": jwt_failure_value}
            )
            assert failed_jwt.status_code == 500
            monkeypatch.undo()
            async with factory() as db:
                row = await db.scalar(select(AuthRefreshToken).where(
                    AuthRefreshToken.token_hash == hash_refresh_token(jwt_failure_value)
                ))
            assert row is not None and row.consumed_at is None

            # A real PostgreSQL lock timeout during token lookup remains 500,
            # proving operational failures are not confused with bad tokens.
            _, lock_row_id, query_failure_value = await seed_refresh(active_user)

            class LockTimeoutSession:
                def __init__(self, wrapped: object) -> None:
                    self.wrapped = wrapped

                async def scalar(self, statement: object) -> object:
                    await self.wrapped.execute(text("SET LOCAL lock_timeout = '100ms'"))
                    return await self.wrapped.scalar(statement)

            async def lock_timeout_session():
                async with factory() as db:
                    yield LockTimeoutSession(db)

            app.dependency_overrides[get_db_session] = lock_timeout_session
            async with app.state.db_engine.connect() as blocker:
                transaction = await blocker.begin()
                try:
                    await blocker.execute(text(
                        "SELECT id FROM auth_refresh_tokens WHERE id = :id FOR UPDATE"
                    ), {"id": lock_row_id})
                    failed_query = await client.post(
                        "/api/v1/auth/refresh",
                        json={"refresh_token": query_failure_value},
                    )
                    assert failed_query.status_code == 500
                finally:
                    await transaction.rollback()
                    app.dependency_overrides.clear()

            # Two independent requests race on one PostgreSQL row lock. One
            # rotates; the other detects reuse and revokes the entire family.
            concurrent_session_id, _, concurrent_value = await seed_refresh(active_user)
            concurrent_responses = await asyncio.gather(*[
                client.post("/api/v1/auth/refresh", json={"refresh_token": concurrent_value})
                for _ in range(2)
            ])
            assert sorted(response.status_code for response in concurrent_responses) == [200, 401]
            winner = next(response for response in concurrent_responses if response.status_code == 200)
            concurrent_access = winner.json()["access_token"]
            async with factory() as db:
                concurrent_session = await db.scalar(
                    select(AuthSession).where(AuthSession.id == concurrent_session_id)
                )
                concurrent_family = list((await db.scalars(select(AuthRefreshToken).where(
                    AuthRefreshToken.session_id == concurrent_session_id
                ))).all())
            assert concurrent_session is not None and concurrent_session.revoked_at is not None
            assert concurrent_family and all(row.revoked_at is not None for row in concurrent_family)
            assert (await auth_me(client, concurrent_access)).status_code == 401

        assert old_value not in caplog.text
        assert result["refresh_token"] not in caplog.text
        assert old_hash not in caplog.text
        assert query_failure_value not in caplog.text

    try:
        command.upgrade(configuration, "head")
        asyncio.run(exercise())
    finally:
        asyncio.run(app.state.db_engine.dispose())
        command.downgrade(configuration, "base")
