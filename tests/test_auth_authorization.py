import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.modules.auth.authorization import require_roles
from app.modules.auth.dependencies import AuthenticatedIdentity
from app.modules.users.models import User


def identity_with_role(role: str) -> AuthenticatedIdentity:
    user = User(
        id=uuid4(), name="Authorization Test", email="authz@example.test",
        password_hash="unused", role=role,
    )
    return AuthenticatedIdentity(user=user, session_id=uuid4())


def test_require_roles_accepts_allowed_role_and_sets() -> None:
    admin = identity_with_role("admin")
    user = identity_with_role("user")

    assert asyncio.run(require_roles("admin")(admin)) is admin
    assert asyncio.run(require_roles("admin", "user")(user)) is user


@pytest.mark.parametrize("role", ["user", "unknown", ""])
def test_require_roles_denies_disallowed_or_invalid_role(role: str) -> None:
    with pytest.raises(HTTPException) as error:
        asyncio.run(require_roles("admin")(identity_with_role(role)))
    assert error.value.status_code == 403


@pytest.mark.parametrize("roles", [(), ("operator",), ("admin", "owner")])
def test_require_roles_configuration_fails_closed(roles: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        require_roles(*roles)
