import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.session import get_db_engine
from app.main import create_app

JWT_TEST_SETTINGS = {
    "jwt_secret": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
    "jwt_issuer": "opsdesk-test",
    "jwt_audience": "opsdesk-api-test",
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/api/v1/health/live", {"status": "ok"}),
        ("/api/v1/health/ready", {"status": "ready"}),
    ],
)
@pytest.mark.anyio
async def test_health_endpoints_return_success(
    path: str, expected: dict[str, str]
) -> None:
    class HealthyConnection:
        async def __aenter__(self) -> "HealthyConnection":
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

        async def execute(self, _statement: object) -> None:
            return None

    class HealthyEngine:
        def connect(self) -> HealthyConnection:
            return HealthyConnection()

    application = create_app(
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://test:test@localhost:5432/test",
            **JWT_TEST_SETTINGS,
        )
    )
    async def provide_healthy_engine() -> HealthyEngine:
        return HealthyEngine()

    application.dependency_overrides[get_db_engine] = provide_healthy_engine
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get(path)

    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.parametrize("path", ["/health/live", "/health/ready"])
@pytest.mark.anyio
async def test_health_endpoints_are_versioned(path: str) -> None:
    application = create_app(
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://test:test@localhost:5432/test",
            **JWT_TEST_SETTINGS,
        )
    )
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get(path)

    assert response.status_code == 404


@pytest.mark.anyio
async def test_readiness_hides_database_connection_error() -> None:
    class UnavailableConnection:
        async def __aenter__(self) -> "UnavailableConnection":
            raise SQLAlchemyError("database credentials must not be returned")

        async def __aexit__(self, *_: object) -> None:
            return None

    class UnavailableEngine:
        def connect(self) -> UnavailableConnection:
            return UnavailableConnection()

    application = create_app(
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://test:test@localhost:5432/test",
            **JWT_TEST_SETTINGS,
        )
    )
    async def provide_unavailable_engine() -> UnavailableEngine:
        return UnavailableEngine()

    application.dependency_overrides[get_db_engine] = provide_unavailable_engine
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get("/api/v1/health/ready")

    assert response.status_code == 503
    assert response.json() == {"detail": {"status": "not_ready"}}


def test_settings_accept_valid_environment() -> None:
    settings = Settings(
        app_env="development",
        database_url="postgresql+psycopg://user:pass@localhost:5432/opsdesk",
        **JWT_TEST_SETTINGS,
    )

    assert settings.app_env == "development"


@pytest.mark.parametrize("environment", ["", "staging", "PRODUCTION"])
def test_settings_reject_missing_or_invalid_environment(environment: str) -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env=environment,
            database_url="postgresql+psycopg://user:pass@localhost:5432/opsdesk",
            **JWT_TEST_SETTINGS,
        )
