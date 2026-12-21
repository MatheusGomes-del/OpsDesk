"""Opaque refresh-token creation and single-use rotation."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.auth.models import AuthRefreshToken, AuthSession
from app.modules.auth.tokens import issue_access_token
from app.modules.users.models import User

REFRESH_TOKEN_TTL = timedelta(days=7)
REFRESH_TOKEN_TTL_SECONDS = int(REFRESH_TOKEN_TTL.total_seconds())


class InvalidRefreshCredentials(ValueError):
    """A refresh credential is unknown, invalid, expired, or no longer usable."""


@dataclass(frozen=True)
class RefreshResult:
    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int


def hash_refresh_token(token: str) -> str:
    """Return the one-way database representation of an opaque refresh token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_refresh_token(
    session_id: UUID, *, now: datetime | None = None
) -> tuple[str, AuthRefreshToken]:
    """Generate a 256-bit opaque token and its persisted hash record."""
    issued = now or datetime.now(timezone.utc)
    token = secrets.token_urlsafe(32)
    record = AuthRefreshToken(
        id=uuid4(),
        session_id=session_id,
        token_hash=hash_refresh_token(token),
        issued_at=issued,
        expires_at=issued + REFRESH_TOKEN_TTL,
    )
    return token, record


async def rotate_refresh_token(
    db: AsyncSession,
    token: str,
    *,
    settings: Settings,
    now: datetime | None = None,
) -> RefreshResult:
    """Atomically consume one refresh token and issue its replacement."""
    current = now or datetime.now(timezone.utc)
    token_hash = hash_refresh_token(token)
    # Discover the owning session without locking the refresh row. All auth
    # mutations acquire locks in the same order: session, then refresh token.
    discovered = await db.scalar(
        select(AuthRefreshToken.session_id).where(
            AuthRefreshToken.token_hash == token_hash
        )
    )
    if discovered is None:
        raise InvalidRefreshCredentials

    session = await db.scalar(
        select(AuthSession)
        .where(AuthSession.id == discovered)
        .with_for_update()
    )
    if session is None:
        raise InvalidRefreshCredentials

    stored = await db.scalar(
        select(AuthRefreshToken)
        .where(
            AuthRefreshToken.token_hash == token_hash,
            AuthRefreshToken.session_id == session.id,
        )
        .with_for_update()
    )
    if stored is None:
        raise InvalidRefreshCredentials

    # A consumed token identifies its own session, so this is safe evidence of
    # reuse. Commit revocation before returning the same generic auth failure.
    if stored.consumed_at is not None:
        try:
            session.revoked_at = current
            session.revoke_reason = "refresh_reuse"
            await db.execute(
                update(AuthRefreshToken)
                .where(
                    AuthRefreshToken.session_id == session.id,
                    AuthRefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=current)
            )
            await db.commit()
        except BaseException:
            try:
                await db.rollback()
            except Exception:
                pass
            raise
        raise InvalidRefreshCredentials

    if (
        stored.revoked_at is not None
        or stored.expires_at <= current
        or session.revoked_at is not None
    ):
        raise InvalidRefreshCredentials

    user = await db.scalar(
        select(User)
        .where(User.id == session.user_id)
        .with_for_update()
    )
    if user is None or not user.is_active:
        raise InvalidRefreshCredentials

    try:
        replacement_value, replacement = create_refresh_token(session.id, now=current)
        db.add(replacement)
        await db.flush()
        stored.consumed_at = current
        stored.replaced_by_id = replacement.id
        await db.flush()
        access_token = issue_access_token(user.id, session.id, settings=settings)
        await db.commit()
    except BaseException:
        try:
            await db.rollback()
        except Exception:
            pass
        raise

    return RefreshResult(
        access_token=access_token,
        refresh_token=replacement_value,
        expires_in=settings.jwt_access_token_minutes * 60,
        refresh_expires_in=REFRESH_TOKEN_TTL_SECONDS,
    )
