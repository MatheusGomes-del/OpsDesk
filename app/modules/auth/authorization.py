"""Reusable fail-closed role authorization dependencies."""

from collections.abc import Callable

from fastapi import Depends, HTTPException, status

from app.modules.auth.dependencies import AuthenticatedIdentity, get_authenticated_identity

VALID_ROLES = frozenset({"admin", "user"})


def require_roles(*allowed_roles: str) -> Callable[..., AuthenticatedIdentity]:
    """Require one of the persisted user roles after normal authentication."""
    allowed = frozenset(allowed_roles)
    if not allowed or not allowed <= VALID_ROLES:
        raise ValueError("allowed_roles must contain admin and/or user")

    async def authorize(
        identity: AuthenticatedIdentity = Depends(get_authenticated_identity),
    ) -> AuthenticatedIdentity:
        role = identity.user.role
        if role not in VALID_ROLES or role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return identity

    return authorize
