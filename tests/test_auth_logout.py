import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.modules.auth.logout import InvalidLogoutSession, revoke_authenticated_session
from app.modules.auth.models import AuthSession


class FakeSession:
    def __init__(self, row: AuthSession | None, failure: str | None = None) -> None:
        self.row = row
        self.failure = failure
        self.events: list[str] = []
        self.update_statement: object | None = None

    async def scalar(self, statement: object) -> AuthSession | None:
        self.events.append("lock-session")
        self.select_statement = statement
        return self.row

    async def execute(self, statement: object) -> object:
        self.events.append("revoke-refresh")
        self.update_statement = statement
        if self.failure == "update":
            raise RuntimeError("database update failed")
        return object()

    async def commit(self) -> None:
        self.events.append("commit")
        if self.failure == "commit":
            raise RuntimeError("database commit failed")

    async def rollback(self) -> None:
        self.events.append("rollback")


def test_logout_revokes_only_owned_session_and_refresh_chain() -> None:
    user_id, session_id = uuid4(), uuid4()
    session = AuthSession(id=session_id, user_id=user_id)
    db = FakeSession(session)

    asyncio.run(revoke_authenticated_session(db, user_id=user_id, session_id=session_id))

    assert session.revoked_at is not None
    assert session.revoke_reason == "logout"
    assert db.events == ["lock-session", "revoke-refresh", "commit"]
    assert "auth_sessions.user_id" in str(db.select_statement)
    assert "auth_refresh_tokens.session_id" in str(db.update_statement)


@pytest.mark.parametrize("failure", ["update", "commit"])
def test_logout_operational_failure_rolls_back(
    failure: str,
) -> None:
    user_id, session_id = uuid4(), uuid4()
    db = FakeSession(AuthSession(id=session_id, user_id=user_id), failure=failure)

    with pytest.raises(RuntimeError, match="failed"):
        asyncio.run(revoke_authenticated_session(db, user_id=user_id, session_id=session_id))

    assert db.events[-1] == "rollback"


def test_logout_rejects_missing_or_unowned_session() -> None:
    db = FakeSession(None)
    with pytest.raises(InvalidLogoutSession):
        asyncio.run(revoke_authenticated_session(db, user_id=uuid4(), session_id=uuid4()))
    assert db.events == ["lock-session"]


def test_logout_is_idempotent_for_request_already_waiting_on_session_lock() -> None:
    user_id, session_id = uuid4(), uuid4()
    session = AuthSession(
        id=session_id,
        user_id=user_id,
        revoked_at=datetime.now(timezone.utc),
        revoke_reason="logout",
    )
    db = FakeSession(session)

    asyncio.run(revoke_authenticated_session(db, user_id=user_id, session_id=session_id))

    assert db.events == ["lock-session"]
