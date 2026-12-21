import asyncio
from datetime import datetime, timedelta, timezone
import os
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher, Type
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, inspect, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.main import create_app
from app.modules.auth.models import AuthRefreshToken, AuthSession
from app.modules.auth.passwords import password_service_from_settings
from app.modules.auth.refresh import hash_refresh_token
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


async def public_tables(database_url: str) -> set[str]:
    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(
                lambda sync_connection: set(
                    inspect(sync_connection).get_table_names(schema="public")
                )
            )
    finally:
        await engine.dispose()


def test_login_creates_session_and_issues_access_token(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert TEST_DATABASE_URL is not None
    tables_before = asyncio.run(public_tables(TEST_DATABASE_URL))
    assert tables_before in (set(), {"alembic_version"}), (
        "OPSDESK_TEST_DATABASE_URL must point to an empty dedicated PostgreSQL database; "
        f"found tables: {sorted(tables_before)}"
    )

    configuration = migration_config(TEST_DATABASE_URL)
    settings = Settings(
        app_env="test",
        database_url=TEST_DATABASE_URL,
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    app = create_app(settings)
    password_service = password_service_from_settings(settings)
    valid_password = "Correct horse battery staple 42!"
    outdated_password = "Old but valid password 42!"
    valid_hash = password_service.hash_password(valid_password)
    outdated_hash = PasswordHasher(
        time_cost=1, memory_cost=8192, parallelism=1, type=Type.ID
    ).hash(outdated_password)
    jwt_failure_password = "JWT failure password 44!"
    jwt_failure_hash = PasswordHasher(
        time_cost=1, memory_cost=8192, parallelism=1, type=Type.ID
    ).hash(jwt_failure_password)
    active_user = User(
        name="Login User",
        email="login@example.test",
        password_hash=valid_hash,
    )
    inactive_user = User(
        name="Inactive Login User",
        email="inactive-login@example.test",
        password_hash=valid_hash,
        is_active=False,
    )
    outdated_user = User(
        name="Outdated Hash User",
        email="outdated@example.test",
        password_hash=outdated_hash,
    )
    jwt_failure_user = User(
        name="JWT Failure User",
        email="jwt-failure@example.test",
        password_hash=jwt_failure_hash,
    )

    async def exercise_login() -> None:
        async with app.state.db_session_factory() as db:
            db.add_all([active_user, inactive_user, outdated_user, jwt_failure_user])
            await db.commit()

        session_factory = app.state.db_session_factory

        async def session_count() -> int:
            async with session_factory() as db:
                return await db.scalar(select(func.count()).select_from(AuthSession))

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/auth/login",
                json={"email": " LOGIN@EXAMPLE.TEST ", "password": valid_password},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["token_type"] == "Bearer"
            assert body["expires_in"] == settings.jwt_access_token_minutes * 60
            assert body["user"]["id"] == str(active_user.id)
            assert set(body["user"]) == {
                "id", "name", "email", "role", "is_active", "created_at"
            }
            assert "password_hash" not in response.text
            assert "refresh_token" in body
            assert settings.jwt_secret not in response.text
            issued_token = body["access_token"]
            issued_refresh_token = body["refresh_token"]
            assert len(issued_refresh_token) >= 43
            assert body["refresh_expires_in"] == 7 * 24 * 60 * 60

            claims = validate_access_token(body["access_token"], settings=settings)
            assert claims["sub"] == str(active_user.id)
            assert isinstance(claims["sid"], str)
            session_id = UUID(claims["sid"])
            async with session_factory() as db:
                persisted_session = await db.scalar(
                    select(AuthSession).where(AuthSession.id == session_id)
                )
            assert persisted_session is not None
            assert persisted_session.user_id == active_user.id
            async with session_factory() as db:
                persisted_refresh = await db.scalar(
                    select(AuthRefreshToken).where(
                        AuthRefreshToken.token_hash == hash_refresh_token(issued_refresh_token)
                    )
                )
            assert persisted_refresh is not None
            assert persisted_refresh.session_id == session_id
            assert persisted_refresh.token_hash != issued_refresh_token
            assert persisted_refresh.expires_at - persisted_refresh.issued_at == timedelta(days=7)
            assert await session_count() == 1

            me = await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {body['access_token']}"},
            )
            assert me.status_code == 200
            assert me.json()["id"] == str(active_user.id)

            bad_password = "Wrong Password 42!"
            unknown_email = "missing@example.test"
            oversized_password = "not-secret-" + ("x" * 1100)
            invalid_requests = [
                ({"email": active_user.email, "password": bad_password}, 401),
                ({"email": unknown_email, "password": valid_password}, 401),
                ({"email": inactive_user.email, "password": valid_password}, 401),
                ({"email": active_user.email}, 422),
                ({"password": valid_password}, 422),
                ({"email": "not-an-email", "password": valid_password}, 422),
                ({"email": active_user.email, "password": oversized_password}, 422),
            ]
            for payload, expected_status in invalid_requests:
                rejected = await client.post("/api/v1/auth/login", json=payload)
                assert rejected.status_code == expected_status
                assert valid_password not in rejected.text
                assert bad_password not in rejected.text
                assert oversized_password not in rejected.text
                if expected_status == 401:
                    assert rejected.json() == {"detail": "Invalid email or password"}
            assert await session_count() == 1

            old_hash_login = await client.post(
                "/api/v1/auth/login",
                json={"email": outdated_user.email, "password": outdated_password},
            )
            assert old_hash_login.status_code == 200
            async with session_factory() as db:
                stored_user = await db.scalar(
                    select(User).where(User.id == outdated_user.id)
                )
            assert stored_user is not None
            assert stored_user.password_hash != outdated_hash
            assert password_service.verify_password(
                outdated_password, stored_user.password_hash
            ).verified
            assert validate_access_token(
                old_hash_login.json()["access_token"], settings=settings
            )["sub"] == str(outdated_user.id)
            assert await session_count() == 2

        class FlushFailureSession:
            def __init__(self, wrapped: object) -> None:
                self.wrapped = wrapped

            async def scalar(self, statement: object) -> object:
                return await self.wrapped.scalar(statement)

            def add(self, instance: object) -> None:
                self.wrapped.add(instance)

            async def flush(self) -> None:
                raise RuntimeError("synthetic session persistence failure")

        async def session_with_failed_flush():
            async with session_factory() as db:
                yield FlushFailureSession(db)

        from app.db.session import get_db_session

        app.dependency_overrides[get_db_session] = session_with_failed_flush
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://test",
            ) as client:
                failed = await client.post(
                    "/api/v1/auth/login",
                    json={"email": active_user.email, "password": valid_password},
                )
            assert failed.status_code == 500
            assert "access_token" not in failed.text
            assert valid_password not in failed.text
            assert await session_count() == 2
        finally:
            app.dependency_overrides.clear()

        # A real BEFORE INSERT trigger makes PostgreSQL reject session
        # persistence during flush; the HTTP layer must expose a 500, not 401.
        async with app.state.db_engine.begin() as connection:
            await connection.execute(text("""
                CREATE FUNCTION reject_auth_session_insert() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'synthetic session insert failure'; END;
                $$ LANGUAGE plpgsql
            """))
            await connection.execute(text("""
                CREATE TRIGGER reject_auth_session_insert
                BEFORE INSERT ON auth_sessions FOR EACH ROW
                EXECUTE FUNCTION reject_auth_session_insert()
            """))
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://test",
            ) as client:
                failed = await client.post(
                    "/api/v1/auth/login",
                    json={"email": active_user.email, "password": valid_password},
                )
            assert failed.status_code == 500
            assert await session_count() == 2
        finally:
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text(
                    "DROP TRIGGER reject_auth_session_insert ON auth_sessions"
                ))
                await connection.execute(text("DROP FUNCTION reject_auth_session_insert()"))

        from app.modules.auth import service as auth_service

        # A JWT failure happens after flush but before commit; PostgreSQL must
        # roll back both the session insert and any conditional hash upgrade.
        original_issue = auth_service.issue_access_token

        def failed_issue(*_args: object, **_kwargs: object) -> str:
            raise RuntimeError("synthetic JWT issuance failure")

        monkeypatch.setattr(auth_service, "issue_access_token", failed_issue)
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            failed = await client.post(
                "/api/v1/auth/login",
                json={"email": jwt_failure_user.email, "password": jwt_failure_password},
            )
        assert failed.status_code == 500
        assert await session_count() == 2
        async with session_factory() as db:
            unchanged_after_jwt_failure = await db.scalar(
                select(User).where(User.id == jwt_failure_user.id)
            )
        assert unchanged_after_jwt_failure is not None
        assert unchanged_after_jwt_failure.password_hash == jwt_failure_hash
        monkeypatch.setattr(auth_service, "issue_access_token", original_issue)

        # A deferred PostgreSQL constraint trigger makes the INSERT succeed at
        # flush and fail at COMMIT, exercising the actual transaction boundary.
        async with app.state.db_engine.begin() as connection:
            await connection.execute(text("""
                CREATE FUNCTION reject_auth_session_commit() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'synthetic deferred session commit failure'; END;
                $$ LANGUAGE plpgsql
            """))
            await connection.execute(text("""
                CREATE CONSTRAINT TRIGGER reject_auth_session_commit
                AFTER INSERT ON auth_sessions DEFERRABLE INITIALLY DEFERRED
                FOR EACH ROW EXECUTE FUNCTION reject_auth_session_commit()
            """))
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://test",
            ) as client:
                failed = await client.post(
                    "/api/v1/auth/login",
                    json={"email": active_user.email, "password": valid_password},
                )
            assert failed.status_code == 500
            assert "401" not in failed.text
            assert await session_count() == 2
        finally:
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text(
                    "DROP TRIGGER reject_auth_session_commit ON auth_sessions"
                ))
                await connection.execute(text("DROP FUNCTION reject_auth_session_commit()"))

        # Two real requests use separate pooled PostgreSQL connections and
        # serialize on SELECT FOR UPDATE; each must get a valid session.
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            concurrent = await asyncio.gather(*[
                client.post("/api/v1/auth/login", json={
                    "email": active_user.email, "password": valid_password
                }) for _ in range(2)
            ])
        assert all(response.status_code == 200 for response in concurrent)
        concurrent_session_ids = {
            validate_access_token(response.json()["access_token"], settings=settings)["sid"]
            for response in concurrent
        }
        assert len(concurrent_session_ids) == 2
        assert await session_count() == 4

        # Hold the user row on an independent connection. The login blocks at
        # FOR UPDATE while the password is changed and committed. Once released,
        # the old password is rejected and no extra session is persisted.
        new_password = "New concurrent password 43!"
        new_hash = password_service.hash_password(new_password)
        async with app.state.db_engine.connect() as blocker:
            transaction = await blocker.begin()
            try:
                await blocker.execute(text("SELECT id FROM users WHERE id = :id FOR UPDATE"),
                                      {"id": active_user.id})
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as client:
                    pending_login = asyncio.create_task(client.post(
                        "/api/v1/auth/login", json={
                            "email": active_user.email, "password": valid_password
                        }
                    ))
                    await asyncio.sleep(0.15)
                    await blocker.execute(text(
                        "UPDATE users SET password_hash = :hash WHERE id = :id"
                    ), {"hash": new_hash, "id": active_user.id})
                    await transaction.commit()
                    raced = await pending_login
                assert raced.status_code == 401
                async with session_factory() as db:
                    changed_user = await db.scalar(
                        select(User).where(User.id == active_user.id)
                    )
                assert changed_user is not None
                assert changed_user.password_hash == new_hash
                assert password_service.verify_password(new_password, changed_user.password_hash).verified
                assert await session_count() == 4
            finally:
                if transaction.is_active:
                    await transaction.rollback()

        # Cause a real PostgreSQL SELECT ... FOR UPDATE failure via lock_timeout.
        class LockTimeoutSession:
            def __init__(self, wrapped: object) -> None:
                self.wrapped = wrapped

            async def scalar(self, statement: object) -> object:
                await self.wrapped.execute(text("SET LOCAL lock_timeout = '100ms'"))
                return await self.wrapped.scalar(statement)

        async def lock_timeout_session():
            async with session_factory() as db:
                yield LockTimeoutSession(db)

        from app.db.session import get_db_session

        app.dependency_overrides[get_db_session] = lock_timeout_session
        async with app.state.db_engine.connect() as blocker:
            transaction = await blocker.begin()
            try:
                await blocker.execute(text(
                    "SELECT id FROM users WHERE id = :id FOR UPDATE"
                ), {"id": active_user.id})
                async with AsyncClient(
                    transport=ASGITransport(app=app, raise_app_exceptions=False),
                    base_url="http://test",
                ) as client:
                    failed_query = await client.post(
                        "/api/v1/auth/login",
                        json={"email": active_user.email, "password": new_password},
                    )
                assert failed_query.status_code == 500
                assert await session_count() == 4
            finally:
                await transaction.rollback()
                app.dependency_overrides.clear()

        assert valid_password not in caplog.text
        assert bad_password not in caplog.text
        assert valid_hash not in caplog.text
        assert issued_token not in caplog.text
        assert issued_refresh_token not in caplog.text
        assert JWT_SECRET not in caplog.text

    try:
        command.upgrade(configuration, "head")
        asyncio.run(exercise_login())
    finally:
        asyncio.run(app.state.db_engine.dispose())
        command.downgrade(configuration, "base")
