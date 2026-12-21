import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.modules.auth import service
from app.modules.auth.passwords import PasswordVerification
from app.modules.auth.service import InvalidCredentials, login_with_password
from app.modules.auth.tokens import validate_access_token
from app.modules.users.models import User

JWT_SECRET = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


def test_invalid_password_does_not_create_session(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    user = User(
        id=uuid4(),
        name="Login User",
        email="login@example.test",
        password_hash="stored-hash",
        is_active=True,
    )

    class FailedPasswordCheck:
        def verify_password(self, password: str, encoded_hash: str) -> PasswordVerification:
            assert password == "wrong-password"
            assert encoded_hash == "stored-hash"
            return PasswordVerification(False)

    class FakeSession:
        added: list[object]

        def __init__(self) -> None:
            self.added = []

        async def scalar(self, _statement: object) -> User:
            return user

        def add(self, instance: object) -> None:
            self.added.append(instance)

    monkeypatch.setattr(
        service, "password_service_from_settings", lambda _settings: FailedPasswordCheck()
    )
    db = FakeSession()
    with pytest.raises(InvalidCredentials):
        asyncio.run(
            login_with_password(
                db,
                email=user.email,
                password="wrong-password",
                settings=settings,
            )
        )
    assert db.added == []


def test_login_rehashes_conditionally_emits_then_commits_before_return(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    now = datetime.now(timezone.utc)
    user = User(
        id=uuid4(),
        name="Login User",
        email="login@example.test",
        password_hash="old-hash",
        is_active=True,
        created_at=now,
    )

    class SuccessfulPasswordCheck:
        def verify_password(self, password: str, encoded_hash: str) -> PasswordVerification:
            assert password == "correct-password"
            assert encoded_hash == "old-hash"
            return PasswordVerification(True, replacement_hash="replacement-hash")

    class UpdateResult:
        rowcount = 1

    class FakeSession:
        events: list[str]
        added: list[object]
        update_statement: object | None

        def __init__(self) -> None:
            self.events = []
            self.added = []
            self.update_statement = None

        async def scalar(self, _statement: object) -> User:
            self.events.append("select-user")
            return user

        async def execute(self, statement: object) -> UpdateResult:
            self.events.append("conditional-rehash")
            self.update_statement = statement
            return UpdateResult()

        def add(self, instance: object) -> None:
            self.events.append("add-session" if not self.added else "add-refresh")
            self.added.append(instance)

        async def flush(self) -> None:
            self.events.append("flush-session" if len(self.added) == 1 else "flush-refresh")
            self.added[-1].id = uuid4()

        async def commit(self) -> None:
            self.events.append("commit")

        async def rollback(self) -> None:
            self.events.append("rollback")

    monkeypatch.setattr(
        service, "password_service_from_settings", lambda _settings: SuccessfulPasswordCheck()
    )
    db = FakeSession()
    issue_token = service.issue_access_token

    def record_issue(user_id: object, session_id: object, *, settings: Settings) -> str:
        assert db.events[-1] == "flush-refresh"
        db.events.append("issue-token")
        return issue_token(user_id, session_id, settings=settings)

    monkeypatch.setattr(service, "issue_access_token", record_issue)
    result = asyncio.run(
        login_with_password(
            db,
            email=user.email,
            password="correct-password",
            settings=settings,
        )
    )

    assert db.events == [
        "select-user",
        "conditional-rehash",
        "add-session",
        "flush-session",
        "add-refresh",
        "flush-refresh",
        "issue-token",
        "commit",
    ]
    assert "users.password_hash" in str(db.update_statement)
    assert len(db.added) == 2
    claims = validate_access_token(result.access_token, settings=settings)
    assert claims["sub"] == str(user.id)
    assert claims["sid"] == str(db.added[0].id)
    assert result.expires_in == 900
    assert len(result.refresh_token) >= 43
    assert result.refresh_expires_in == 7 * 24 * 60 * 60


@pytest.mark.parametrize("failure", ["issue", "commit"])
def test_token_or_commit_failure_rolls_back_and_returns_no_token(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    user = User(
        id=uuid4(), name="Login User", email="login@example.test",
        password_hash="stored-hash", is_active=True,
    )

    class PasswordCheck:
        def verify_password(self, _password: str, _encoded_hash: str) -> PasswordVerification:
            return PasswordVerification(True)

    class FakeSession:
        def __init__(self) -> None:
            self.events: list[str] = []
            self.added: list[object] = []

        async def scalar(self, _statement: object) -> User:
            return user

        def add(self, value: object) -> None:
            self.added.append(value)
            self.events.append("add")

        async def flush(self) -> None:
            self.added[-1].id = uuid4()
            self.events.append("flush")

        async def commit(self) -> None:
            self.events.append("commit")
            if failure == "commit":
                raise RuntimeError("database commit failed")

        async def rollback(self) -> None:
            self.events.append("rollback")
            self.added.clear()

    monkeypatch.setattr(service, "password_service_from_settings", lambda _settings: PasswordCheck())
    db = FakeSession()
    if failure == "issue":
        def fail_issue(*_args: object, **_kwargs: object) -> str:
            raise RuntimeError("jwt emission failed")

        monkeypatch.setattr(service, "issue_access_token", fail_issue)
    with pytest.raises(RuntimeError, match="failed"):
        asyncio.run(login_with_password(
            db, email=user.email, password="correct-password", settings=settings
        ))
    assert db.events[-1] == "rollback"
    assert db.added == []


def test_nonexistent_or_inactive_user_is_rejected_without_password_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )

    class PasswordCheckMustNotRun:
        def verify_password(self, _password: str, _encoded_hash: str) -> PasswordVerification:
            pytest.fail("password verification must not run for an unavailable account")

    monkeypatch.setattr(
        service, "password_service_from_settings", lambda _settings: PasswordCheckMustNotRun()
    )

    class FakeSession:
        def __init__(self, user: User | None) -> None:
            self.user = user
            self.added: list[object] = []

        async def scalar(self, _statement: object) -> User | None:
            return self.user

        def add(self, instance: object) -> None:
            self.added.append(instance)

    candidates = [
        FakeSession(None),
        FakeSession(
            User(
                id=uuid4(),
                name="Inactive",
                email="inactive@example.test",
                password_hash="stored-hash",
                is_active=False,
            )
        ),
    ]
    for db in candidates:
        with pytest.raises(InvalidCredentials):
            asyncio.run(
                login_with_password(
                    db,
                    email="candidate@example.test",
                    password="candidate-password",
                    settings=settings,
                )
            )
        assert db.added == []
