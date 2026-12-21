"""Persistent revocation of one authenticated session."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import AuthRefreshToken, AuthSession


class InvalidLogoutSession(ValueError):
    """The authenticated user/session association no longer exists."""


async def revoke_authenticated_session(
    db: AsyncSession,
    *,
    user_id: UUID,
    session_id: UUID,
) -> None:
    """Revoke only the authenticated session and its remaining refresh tokens."""
    session = await db.scalar(
        select(AuthSession)
        .where(AuthSession.id == session_id, AuthSession.user_id == user_id)
        .with_for_update()
    )
    if session is None:
        raise InvalidLogoutSession

    # A concurrent logout may have completed while this request waited on the
    # same session lock. It is already safely revoked, so this is a no-op.
    if session.revoked_at is not None:
        return

    now = datetime.now(timezone.utc)
    try:
        session.revoked_at = now
        session.revoke_reason = "logout"
        await db.execute(
            update(AuthRefreshToken)
            .where(
                AuthRefreshToken.session_id == session_id,
                AuthRefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await db.commit()
    except BaseException:
        try:
            await db.rollback()
        except Exception:
            pass
        raise
