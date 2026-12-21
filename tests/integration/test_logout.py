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
from app.modules.auth.models import AuthRefreshToken, AuthSession
from app.modules.auth.refresh import create_refresh_token, hash_refresh_token
from app.modules.auth.tokens import issue_access_token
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


def test_logout_revocation_failures_idempotency_and_refresh_races(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert TEST_DATABASE_URL is not None
    settings = Settings(
        app_env="test",
        database_url=TEST_DATABASE_URL,
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    app = create_app(settings)

    async def wait_for_active_query(fragment: str, *, wait_for_lock: bool = False) -> None:
        deadline = asyncio.get_running_loop().time() + 5
        while asyncio.get_running_loop().time() < deadline:
            async with app.state.db_engine.connect() as connection:
                result = await connection.execute(text("""
                    SELECT count(*) FROM pg_stat_activity
                    WHERE datname = current_database()
                      AND pid <> pg_backend_pid()
                      AND query ILIKE :fragment
                      AND (:wait_for_lock = false OR wait_event_type = 'Lock')
                """), {
                    "fragment": f"%{fragment}%",
                    "wait_for_lock": wait_for_lock,
                })
                if result.scalar_one() > 0:
                    return
            await asyncio.sleep(0.01)
        raise AssertionError(f"PostgreSQL query did not reach expected state: {fragment}")

    async def exercise() -> None:
        active = User(
            name="Logout User", email="logout@example.test",
            password_hash="test-only-hash",
        )
        inactive = User(
            name="Inactive Logout User", email="inactive-logout@example.test",
            password_hash="test-only-hash", is_active=False,
        )
        async with app.state.db_session_factory() as db:
            db.add_all([active, inactive])
            await db.commit()

        factory = app.state.db_session_factory

        async def seed(user: User = active) -> tuple[UUID, str, str, UUID]:
            session = AuthSession(user_id=user.id)
            async with factory() as db:
                db.add(session)
                await db.flush()
                refresh_value, refresh_row = create_refresh_token(session.id)
                db.add(refresh_row)
                await db.commit()
            access_value = issue_access_token(user.id, session.id, settings=settings)
            return session.id, access_value, refresh_value, refresh_row.id

        async def check_session(session_id: UUID) -> AuthSession | None:
            async with factory() as db:
                return await db.scalar(
                    select(AuthSession).where(AuthSession.id == session_id)
                )

        async def check_refresh(refresh_id: UUID) -> AuthRefreshToken | None:
            async with factory() as db:
                return await db.scalar(
                    select(AuthRefreshToken).where(AuthRefreshToken.id == refresh_id)
                )

        async def me(client: AsyncClient, token: str):
            return await client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
            )

        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            session_id, access, refresh_value, refresh_id = await seed()
            assert (await client.post("/api/v1/auth/logout")).status_code == 401
            assert (await client.post(
                "/api/v1/auth/logout", headers={"Authorization": "Bearer invalid"}
            )).status_code == 401
            expired_access = issue_access_token(
                active.id, session_id, settings=settings,
                now=datetime.now(timezone.utc) - timedelta(hours=1),
            )
            assert (await client.post("/api/v1/auth/logout", headers={
                "Authorization": f"Bearer {expired_access}"
            })).status_code == 401

            logout_response = await client.post(
                "/api/v1/auth/logout",
                headers={"Authorization": f"Bearer {access}"},
            )
            assert logout_response.status_code == 204
            assert logout_response.content == b""
            revoked = await check_session(session_id)
            revoked_refresh = await check_refresh(refresh_id)
            assert revoked is not None and revoked.revoked_at is not None
            assert revoked.revoke_reason == "logout"
            assert revoked_refresh is not None and revoked_refresh.revoked_at is not None
            assert (await me(client, access)).status_code == 401
            assert (await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": refresh_value}
            )).status_code == 401
            # A later repeated request is rejected by the existing identity
            # dependency; its state effect remains idempotent.
            assert (await client.post(
                "/api/v1/auth/logout",
                headers={"Authorization": f"Bearer {access}"},
            )).status_code == 401
            assert (await check_session(session_id)).revoked_at == revoked.revoked_at

            # A well-formed JWT whose session row is absent is not authorized.
            missing_access = issue_access_token(active.id, uuid4(), settings=settings)
            assert (await client.post("/api/v1/auth/logout", headers={
                "Authorization": f"Bearer {missing_access}"
            })).status_code == 401

            inactive_session_id, inactive_access, _, _ = await seed(inactive)
            assert inactive_session_id
            assert (await client.post("/api/v1/auth/logout", headers={
                "Authorization": f"Bearer {inactive_access}"
            })).status_code == 401

            # A queued second logout that authenticated before the first commit
            # is a no-op success. A trigger holds the first update long enough
            # for both dependency checks and both service calls to overlap.
            concurrent_id, concurrent_access, _, _ = await seed()
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text("""
                    CREATE FUNCTION delay_logout_update() RETURNS trigger AS $$
                    BEGIN PERFORM pg_sleep(0.35); RETURN NEW; END;
                    $$ LANGUAGE plpgsql
                """))
                await connection.execute(text("""
                    CREATE TRIGGER delay_logout_update BEFORE UPDATE OF revoked_at
                    ON auth_sessions FOR EACH ROW EXECUTE FUNCTION delay_logout_update()
                """))
            try:
                parallel_logouts = [asyncio.create_task(client.post(
                    "/api/v1/auth/logout",
                    headers={"Authorization": f"Bearer {concurrent_access}"},
                )) for _ in range(2)]
                await wait_for_active_query("UPDATE auth_sessions SET revoked_at")
                await wait_for_active_query("FOR UPDATE", wait_for_lock=True)
                logouts = await asyncio.gather(*parallel_logouts)
                assert [response.status_code for response in logouts] == [204, 204]
                assert (await check_session(concurrent_id)).revoked_at is not None
            finally:
                async with app.state.db_engine.begin() as connection:
                    await connection.execute(text(
                        "DROP TRIGGER delay_logout_update ON auth_sessions"
                    ))
                    await connection.execute(text("DROP FUNCTION delay_logout_update()"))

            # Refresh owns the session lock first; logout waits, then revokes
            # the newly rotated token and access JWT after refresh commits.
            refresh_first_id, refresh_first_access, refresh_first_value, _ = await seed()
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text("""
                    CREATE FUNCTION delay_refresh_update() RETURNS trigger AS $$
                    BEGIN PERFORM pg_sleep(0.35); RETURN NEW; END;
                    $$ LANGUAGE plpgsql
                """))
                await connection.execute(text("""
                    CREATE TRIGGER delay_refresh_update BEFORE UPDATE OF consumed_at
                    ON auth_refresh_tokens FOR EACH ROW EXECUTE FUNCTION delay_refresh_update()
                """))
            try:
                refresh_task = asyncio.create_task(client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": refresh_first_value}
                ))
                await wait_for_active_query("UPDATE auth_refresh_tokens SET consumed_at")
                logout_task = asyncio.create_task(client.post(
                    "/api/v1/auth/logout",
                    headers={"Authorization": f"Bearer {refresh_first_access}"},
                ))
                await wait_for_active_query("FOR UPDATE", wait_for_lock=True)
                refresh_response, logout_after_refresh = await asyncio.gather(
                    refresh_task, logout_task
                )
                assert refresh_response.status_code == 200
                assert logout_after_refresh.status_code == 204
                rotated = refresh_response.json()
                assert (await me(client, rotated["access_token"])).status_code == 401
                assert (await client.post("/api/v1/auth/refresh", json={
                    "refresh_token": rotated["refresh_token"]
                })).status_code == 401
                assert (await check_session(refresh_first_id)).revoked_at is not None
            finally:
                async with app.state.db_engine.begin() as connection:
                    await connection.execute(text(
                        "DROP TRIGGER delay_refresh_update ON auth_refresh_tokens"
                    ))
                    await connection.execute(text("DROP FUNCTION delay_refresh_update()"))

            # Logout owns the same session lock first; refresh then wakes and
            # observes revoked state, so no replacement token can be issued.
            logout_first_id, logout_first_access, logout_first_value, logout_first_refresh_id = await seed()
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text("""
                    CREATE FUNCTION delay_session_revoke() RETURNS trigger AS $$
                    BEGIN PERFORM pg_sleep(0.35); RETURN NEW; END;
                    $$ LANGUAGE plpgsql
                """))
                await connection.execute(text("""
                    CREATE TRIGGER delay_session_revoke BEFORE UPDATE OF revoked_at
                    ON auth_sessions FOR EACH ROW EXECUTE FUNCTION delay_session_revoke()
                """))
            try:
                logout_task = asyncio.create_task(client.post(
                    "/api/v1/auth/logout",
                    headers={"Authorization": f"Bearer {logout_first_access}"},
                ))
                await wait_for_active_query("UPDATE auth_sessions SET revoked_at")
                refresh_task = asyncio.create_task(client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": logout_first_value}
                ))
                await wait_for_active_query("FOR UPDATE", wait_for_lock=True)
                logout_response, refresh_response = await asyncio.gather(
                    logout_task, refresh_task
                )
                assert logout_response.status_code == 204
                assert refresh_response.status_code == 401
                assert (await check_session(logout_first_id)).revoked_at is not None
                assert (await check_refresh(logout_first_refresh_id)).revoked_at is not None
                assert (await me(client, logout_first_access)).status_code == 401
            finally:
                async with app.state.db_engine.begin() as connection:
                    await connection.execute(text(
                        "DROP TRIGGER delay_session_revoke ON auth_sessions"
                    ))
                    await connection.execute(text("DROP FUNCTION delay_session_revoke()"))

            # Database UPDATE and deferred COMMIT failures both return 500 and
            # roll back session plus refresh-token revocation.
            update_id, update_access, _, update_refresh_id = await seed()
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text("""
                    CREATE FUNCTION reject_logout_update() RETURNS trigger AS $$
                    BEGIN RAISE EXCEPTION 'synthetic logout update failure'; END;
                    $$ LANGUAGE plpgsql
                """))
                await connection.execute(text("""
                    CREATE TRIGGER reject_logout_update BEFORE UPDATE OF revoked_at
                    ON auth_sessions FOR EACH ROW EXECUTE FUNCTION reject_logout_update()
                """))
            try:
                failed_update = await client.post(
                    "/api/v1/auth/logout",
                    headers={"Authorization": f"Bearer {update_access}"},
                )
                assert failed_update.status_code == 500
                assert (await check_session(update_id)).revoked_at is None
                assert (await check_refresh(update_refresh_id)).revoked_at is None
            finally:
                async with app.state.db_engine.begin() as connection:
                    await connection.execute(text(
                        "DROP TRIGGER reject_logout_update ON auth_sessions"
                    ))
                    await connection.execute(text("DROP FUNCTION reject_logout_update()"))

            commit_id, commit_access, _, commit_refresh_id = await seed()
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text("""
                    CREATE FUNCTION reject_logout_commit() RETURNS trigger AS $$
                    BEGIN RAISE EXCEPTION 'synthetic logout commit failure'; END;
                    $$ LANGUAGE plpgsql
                """))
                await connection.execute(text("""
                    CREATE CONSTRAINT TRIGGER reject_logout_commit
                    AFTER UPDATE ON auth_sessions DEFERRABLE INITIALLY DEFERRED
                    FOR EACH ROW EXECUTE FUNCTION reject_logout_commit()
                """))
            try:
                failed_commit = await client.post(
                    "/api/v1/auth/logout",
                    headers={"Authorization": f"Bearer {commit_access}"},
                )
                assert failed_commit.status_code == 500
                assert (await check_session(commit_id)).revoked_at is None
                assert (await check_refresh(commit_refresh_id)).revoked_at is None
            finally:
                async with app.state.db_engine.begin() as connection:
                    await connection.execute(text(
                        "DROP TRIGGER reject_logout_commit ON auth_sessions"
                    ))
                    await connection.execute(text("DROP FUNCTION reject_logout_commit()"))

            # Operational row-lock failure in the logout UPDATE path is not 401.
            query_id, query_access, _, _ = await seed()

            class LockTimeoutSession:
                def __init__(self, wrapped: object) -> None:
                    self.wrapped = wrapped

                async def scalar(self, statement: object) -> object:
                    await self.wrapped.execute(text("SET LOCAL lock_timeout = '100ms'"))
                    return await self.wrapped.scalar(statement)

                async def execute(self, statement: object) -> object:
                    return await self.wrapped.execute(statement)

                async def commit(self) -> None:
                    await self.wrapped.commit()

                async def rollback(self) -> None:
                    await self.wrapped.rollback()

            async def lock_timeout_session():
                async with factory() as db:
                    yield LockTimeoutSession(db)

            app.dependency_overrides[get_db_session] = lock_timeout_session
            async with app.state.db_engine.connect() as blocker:
                transaction = await blocker.begin()
                try:
                    await blocker.execute(text(
                        "SELECT id FROM auth_sessions WHERE id = :id FOR UPDATE"
                    ), {"id": query_id})
                    failed_query = await client.post(
                        "/api/v1/auth/logout",
                        headers={"Authorization": f"Bearer {query_access}"},
                    )
                    assert failed_query.status_code == 500
                finally:
                    await transaction.rollback()
                    app.dependency_overrides.clear()

        assert JWT_SECRET not in caplog.text

    try:
        command.upgrade(migration_config(TEST_DATABASE_URL), "head")
        asyncio.run(exercise())
    finally:
        asyncio.run(app.state.db_engine.dispose())
        command.downgrade(migration_config(TEST_DATABASE_URL), "base")
