import asyncio
import base64
from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.db.session import get_db_session
from app.main import create_app
from app.modules.auth.models import AuthSession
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


def tamper_jwt_signature(token: str) -> str:
    header, payload, encoded_signature = token.split(".")
    signature = bytearray(
        base64.urlsafe_b64decode(
            encoded_signature + "=" * (-len(encoded_signature) % 4)
        )
    )
    signature[0] ^= 0x01
    tampered_signature = base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
    return f"{header}.{payload}.{tampered_signature}"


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


def test_authentication_checks_persisted_user_and_session_state() -> None:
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
    now = datetime.now(timezone.utc)

    active_user = User(
        id=uuid4(),
        name="Active User",
        email="active@example.test",
        password_hash="synthetic-password-hash",
    )
    inactive_user = User(
        id=uuid4(),
        name="Inactive User",
        email="inactive@example.test",
        password_hash="synthetic-password-hash",
        is_active=False,
    )
    other_user = User(
        id=uuid4(),
        name="Other User",
        email="other@example.test",
        password_hash="synthetic-password-hash",
    )
    active_session = AuthSession(id=uuid4(), user_id=active_user.id)
    inactive_users_session = AuthSession(id=uuid4(), user_id=inactive_user.id)
    revoked_session = AuthSession(
        id=uuid4(), user_id=active_user.id, revoked_at=now, revoke_reason="test"
    )
    other_users_session = AuthSession(id=uuid4(), user_id=other_user.id)

    async def exercise_authentication() -> None:
        async with app.state.db_session_factory() as db:
            db.add_all([active_user, inactive_user, other_user])
            await db.flush()
            db.add_all(
                [
                    active_session,
                    inactive_users_session,
                    revoked_session,
                    other_users_session,
                ]
            )
            await db.commit()

        active_token = issue_access_token(active_user.id, active_session.id, settings=settings)
        inactive_token = issue_access_token(
            inactive_user.id, inactive_users_session.id, settings=settings
        )
        nonexistent_user_token = issue_access_token(uuid4(), active_session.id, settings=settings)
        nonexistent_session_token = issue_access_token(active_user.id, uuid4(), settings=settings)
        revoked_token = issue_access_token(active_user.id, revoked_session.id, settings=settings)
        mismatched_token = issue_access_token(
            active_user.id, other_users_session.id, settings=settings
        )
        expired_token = issue_access_token(
            active_user.id,
            active_session.id,
            settings=settings,
            now=now - timedelta(hours=1),
        )
        tampered_token = tamper_jwt_signature(active_token)

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {active_token}"}
            )
            assert response.status_code == 200
            assert response.json() == {
                "id": str(active_user.id),
                "name": active_user.name,
                "email": active_user.email,
                "role": "user",
                "is_active": True,
                "created_at": response.json()["created_at"],
            }
            assert set(response.json()) == {
                "id", "name", "email", "role", "is_active", "created_at"
            }
            assert "password_hash" not in response.text
            assert active_token not in response.text
            assert settings.jwt_secret not in response.text

            for headers in (
                {},
                {"Authorization": "Basic synthetic"},
                {"Authorization": "Bearer malformed"},
                {"Authorization": f"Bearer {expired_token}"},
                {"Authorization": f"Bearer {tampered_token}"},
                {"Authorization": f"Bearer {nonexistent_user_token}"},
                {"Authorization": f"Bearer {inactive_token}"},
                {"Authorization": f"Bearer {nonexistent_session_token}"},
                {"Authorization": f"Bearer {revoked_token}"},
                {"Authorization": f"Bearer {mismatched_token}"},
            ):
                rejected = await client.get("/api/v1/auth/me", headers=headers)
                assert rejected.status_code == 401, rejected.text
                assert rejected.headers["www-authenticate"] == "Bearer"
                assert rejected.json() == {
                    "detail": "Invalid authentication credentials"
                }

        async def fail_database_session():
            raise RuntimeError("database connection details must not be returned")
            yield  # Make this an async generator dependency.

        app.dependency_overrides[get_db_session] = fail_database_session
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app, raise_app_exceptions=False),
                base_url="http://test",
            ) as client:
                response = await client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {active_token}"},
                )
            assert response.status_code == 500
            assert response.status_code != 401
            assert "database connection details" not in response.text
        finally:
            app.dependency_overrides.clear()

    try:
        command.upgrade(configuration, "head")
        asyncio.run(exercise_authentication())
    finally:
        asyncio.run(app.state.db_engine.dispose())
        command.downgrade(configuration, "base")
