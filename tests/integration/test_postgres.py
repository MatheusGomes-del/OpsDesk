import asyncio
import os
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.db.session import get_db_session
from app.main import create_app

TEST_DATABASE_URL = os.getenv("OPSDESK_TEST_DATABASE_URL")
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


def test_postgres_readiness_and_empty_baseline_migration() -> None:
    assert TEST_DATABASE_URL is not None
    tables_before = asyncio.run(public_tables(TEST_DATABASE_URL))
    assert tables_before in (set(), {"alembic_version"}) and not migration_version_rows(
        TEST_DATABASE_URL
    ), (
        "OPSDESK_TEST_DATABASE_URL must point to an empty dedicated database "
        "(or one containing only an empty Alembic version table); "
        f"found tables: {sorted(tables_before)}"
    )

    configuration = migration_config(TEST_DATABASE_URL)
    try:
        command.upgrade(configuration, "head")

        with create_engine(TEST_DATABASE_URL).connect() as connection:
            current_database = connection.scalar(text("SELECT current_database()"))
            migration_revision = connection.scalar(
                text("SELECT version_num FROM public.alembic_version")
            )

        assert current_database
        assert migration_revision == "0001_empty_baseline"
        assert asyncio.run(public_tables(TEST_DATABASE_URL)) == {"alembic_version"}

        app = create_app(
            Settings(app_env="test", database_url=TEST_DATABASE_URL)
        )

        async def verify_readiness() -> None:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                response = await client.get("/api/v1/health/ready")
            assert response.status_code == 200
            assert response.json() == {"status": "ready"}

        async def verify_session_cleanup() -> None:
            request = SimpleNamespace(
                app=SimpleNamespace(
                    state=SimpleNamespace(
                        db_session_factory=async_sessionmaker(
                            app.state.db_engine,
                            expire_on_commit=False,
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

        async def verify_database_operations() -> None:
            try:
                await verify_readiness()
                await verify_session_cleanup()
            finally:
                await app.state.db_engine.dispose()

        asyncio.run(verify_database_operations())
    finally:
        command.downgrade(configuration, "base")

    assert asyncio.run(public_tables(TEST_DATABASE_URL)) == {"alembic_version"}
    assert migration_version_rows(TEST_DATABASE_URL) == []
