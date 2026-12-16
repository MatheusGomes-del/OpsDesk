import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app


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
    async with AsyncClient(
        transport=ASGITransport(app=create_app(Settings(app_env="test"))),
        base_url="http://test",
    ) as client:
        response = await client.get(path)

    assert response.status_code == 200
    assert response.json() == expected


@pytest.mark.parametrize("path", ["/health/live", "/health/ready"])
@pytest.mark.anyio
async def test_health_endpoints_are_versioned(path: str) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=create_app(Settings(app_env="test"))),
        base_url="http://test",
    ) as client:
        response = await client.get(path)

    assert response.status_code == 404


def test_settings_accept_valid_environment() -> None:
    settings = Settings(app_env="development")

    assert settings.app_env == "development"


@pytest.mark.parametrize("environment", ["", "staging", "PRODUCTION"])
def test_settings_reject_missing_or_invalid_environment(environment: str) -> None:
    with pytest.raises(ValidationError):
        Settings(app_env=environment)
