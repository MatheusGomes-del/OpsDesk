import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.core.config import Settings
from app.modules.auth.dependencies import get_authenticated_identity
from app.modules.auth.tokens import issue_access_token
from app.modules.users.models import User

JWT_SECRET = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


def test_authentication_dependency_returns_typed_identity_for_valid_token() -> None:
    user_id, session_id = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    user = User(
        id=user_id,
        name="Auth User",
        email="auth@example.test",
        password_hash="synthetic-hash",
        created_at=now,
    )

    class FakeSession:
        statement = None

        async def scalar(self, statement: object) -> User:
            self.statement = statement
            return user

    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)))
    database = FakeSession()
    token = issue_access_token(user_id, session_id, settings=settings, now=now)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    result = asyncio.run(get_authenticated_identity(request, credentials, database))
    assert result.user is user
    assert result.session_id == session_id
    assert database.statement is not None


def test_invalid_bearer_token_returns_generic_401() -> None:
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)))

    class UnusedSession:
        async def scalar(self, _statement: object) -> None:
            pytest.fail("database must not be queried for an invalid token")

    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="malformed")
    with pytest.raises(HTTPException) as error:
        asyncio.run(get_authenticated_identity(request, credentials, UnusedSession()))
    assert error.value.status_code == 401
    assert error.value.detail == "Invalid authentication credentials"


def test_database_errors_are_not_converted_to_401() -> None:
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)))
    user_id, session_id = uuid4(), uuid4()
    token = issue_access_token(user_id, session_id, settings=settings)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    class BrokenSession:
        async def scalar(self, _statement: object) -> None:
            raise RuntimeError("database unavailable")

    with pytest.raises(RuntimeError, match="database unavailable"):
        asyncio.run(get_authenticated_identity(request, credentials, BrokenSession()))
