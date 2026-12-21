import asyncio
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.session import get_db_session
from app.main import create_app

TEST_DATABASE_URL = os.getenv("OPSDESK_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set OPSDESK_TEST_DATABASE_URL to an empty, dedicated PostgreSQL database",
)

BUSINESS_TABLES = {"users", "auth_sessions", "auth_refresh_tokens"}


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


def migration_version_rows(database_url: str) -> list[str]:
    with create_engine(database_url).connect() as connection:
        exists = connection.scalar(
            text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
        )
        if not exists:
            return []
        return list(
            connection.scalars(text("SELECT version_num FROM public.alembic_version"))
        )


def assert_delivery3_schema(database_url: str) -> None:
    expected_tables = BUSINESS_TABLES | {"alembic_version"}
    assert asyncio.run(public_tables(database_url)) == expected_tables
    assert migration_version_rows(database_url) == ["0002_users_auth"]

    with create_engine(database_url).connect() as connection:
        inspector = inspect(connection)
        assert inspector.get_pk_constraint("users")["constrained_columns"] == ["id"]
        assert inspector.get_pk_constraint("auth_sessions")["constrained_columns"] == ["id"]
        assert inspector.get_pk_constraint("auth_refresh_tokens")["constrained_columns"] == [
            "id"
        ]

        unique_constraints = {
            (table, constraint["name"])
            for table in BUSINESS_TABLES
            for constraint in inspector.get_unique_constraints(table)
        }
        assert unique_constraints == {
            ("users", "uq_users_email"),
            ("auth_refresh_tokens", "uq_auth_refresh_tokens_token_hash"),
        }

        check_constraints = inspector.get_check_constraints("users")
        assert {constraint["name"] for constraint in check_constraints} == {
            "ck_users_role"
        }
        check_expression = check_constraints[0]["sqltext"]
        assert all(value in check_expression for value in ("role", "admin", "user"))

        expected_indexes = {
            "auth_sessions": {"ix_auth_sessions_user_id"},
            "auth_refresh_tokens": {
                "ix_auth_refresh_tokens_session_id",
                "ix_auth_refresh_tokens_expires_at",
            },
        }
        for table, names in expected_indexes.items():
            assert names <= {index["name"] for index in inspector.get_indexes(table)}

        session_fks = inspector.get_foreign_keys("auth_sessions")
        assert [
            (tuple(fk["constrained_columns"]), fk["referred_table"], fk["options"])
            for fk in session_fks
        ] == [(('user_id',), "users", {"ondelete": "CASCADE"})]

        refresh_fks = {
            (
                tuple(fk["constrained_columns"]),
                fk["referred_table"],
                tuple(sorted(fk["options"].items())),
            )
            for fk in inspector.get_foreign_keys("auth_refresh_tokens")
        }
        assert refresh_fks == {
            (("session_id",), "auth_sessions", (("ondelete", "CASCADE"),)),
            (("replaced_by_id",), "auth_refresh_tokens", (("ondelete", "SET NULL"),)),
        }

        user_columns = {column["name"]: column for column in inspector.get_columns("users")}
        assert user_columns["role"]["nullable"] is False
        assert user_columns["is_active"]["nullable"] is False
        assert user_columns["role"]["default"] is not None
        assert user_columns["is_active"]["default"] is not None


def assert_database_enforces_users_auth_constraints(database_url: str) -> None:
    engine = create_engine(database_url)
    user_id = uuid4()
    session_id = uuid4()
    old_token_id = uuid4()
    replacement_token_id = uuid4()

    with engine.begin() as connection:
        defaults = connection.execute(
            text(
                "INSERT INTO users (id, name, email, password_hash) "
                "VALUES (:id, 'Validation User', 'validation@example.test', 'fake-hash') "
                "RETURNING role, is_active"
            ),
            {"id": user_id},
        ).one()
        assert defaults == ("user", True)

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, name, email, password_hash) "
                    "VALUES (:id, 'Duplicate', 'validation@example.test', 'fake-hash')"
                ),
                {"id": uuid4()},
            )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, name, email, password_hash, role) "
                    "VALUES (:id, 'Invalid Role', 'invalid@example.test', 'fake-hash', 'service')"
                ),
                {"id": uuid4()},
            )

    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO auth_sessions (id, user_id) VALUES (:id, :user_id)"),
            {"id": session_id, "user_id": user_id},
        )
        for token_id, token_hash in (
            (old_token_id, "old-fake-token-hash"),
            (replacement_token_id, "replacement-fake-token-hash"),
        ):
            connection.execute(
                text(
                    "INSERT INTO auth_refresh_tokens (id, session_id, token_hash, expires_at) "
                    "VALUES (:id, :session_id, :token_hash, now() + interval '1 day')"
                ),
                {
                    "id": token_id,
                    "session_id": session_id,
                    "token_hash": token_hash,
                },
            )
        connection.execute(
            text(
                "UPDATE auth_refresh_tokens SET replaced_by_id = :replacement_id "
                "WHERE id = :old_id"
            ),
            {"replacement_id": replacement_token_id, "old_id": old_token_id},
        )

    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM auth_refresh_tokens WHERE id = :id"),
            {"id": replacement_token_id},
        )
        assert connection.scalar(
            text("SELECT replaced_by_id FROM auth_refresh_tokens WHERE id = :id"),
            {"id": old_token_id},
        ) is None
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        assert connection.scalar(
            text("SELECT count(*) FROM auth_sessions WHERE id = :id"),
            {"id": session_id},
        ) == 0
        assert connection.scalar(
            text("SELECT count(*) FROM auth_refresh_tokens WHERE session_id = :id"),
            {"id": session_id},
        ) == 0

    engine.dispose()


def test_postgres_users_auth_migration_lifecycle() -> None:
    assert TEST_DATABASE_URL is not None
    tables_before = asyncio.run(public_tables(TEST_DATABASE_URL))
    assert tables_before in (set(), {"alembic_version"}) and not migration_version_rows(
        TEST_DATABASE_URL
    ), (
        "OPSDESK_TEST_DATABASE_URL must point to an empty dedicated PostgreSQL database "
        "(or one containing only an empty Alembic version table); "
        f"found tables: {sorted(tables_before)}"
    )

    configuration = migration_config(TEST_DATABASE_URL)
    try:
        command.upgrade(configuration, "head")
        assert_delivery3_schema(TEST_DATABASE_URL)
        assert_database_enforces_users_auth_constraints(TEST_DATABASE_URL)

        app = create_app(
            Settings(
                app_env="test",
                database_url=TEST_DATABASE_URL,
                jwt_secret="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
                jwt_issuer="opsdesk-test",
                jwt_audience="opsdesk-api-test",
            )
        )

        async def verify_application_database_access() -> None:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                response = await client.get("/api/v1/health/ready")
            assert response.status_code == 200
            assert response.json() == {"status": "ready"}

            request = SimpleNamespace(
                app=SimpleNamespace(
                    state=SimpleNamespace(
                        db_session_factory=async_sessionmaker(
                            app.state.db_engine, expire_on_commit=False
                        )
                    )
                )
            )
            session_dependency = get_db_session(request)
            session = await anext(session_dependency)
            await session.execute(text("SELECT 1"))
            assert session.in_transaction()
            await session_dependency.aclose()
            assert not session.in_transaction()

        try:
            asyncio.run(verify_application_database_access())
        finally:
            asyncio.run(app.state.db_engine.dispose())

        command.downgrade(configuration, "0001_empty_baseline")
        assert asyncio.run(public_tables(TEST_DATABASE_URL)) == {"alembic_version"}
        assert migration_version_rows(TEST_DATABASE_URL) == ["0001_empty_baseline"]

        command.upgrade(configuration, "head")
        assert_delivery3_schema(TEST_DATABASE_URL)
    finally:
        command.downgrade(configuration, "base")

    assert asyncio.run(public_tables(TEST_DATABASE_URL)) == {"alembic_version"}
    assert migration_version_rows(TEST_DATABASE_URL) == []
