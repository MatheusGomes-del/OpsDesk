from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.auth.models import AuthSession
from app.modules.auth.passwords import password_service_from_settings
from app.modules.auth.refresh import create_refresh_token
from app.modules.auth.tokens import issue_access_token
from app.modules.users.models import User


class InvalidCredentials(ValueError):
    """Login failed without identifying which credential was invalid."""


@dataclass(frozen=True)
class LoginResult:
    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int
    user: User


async def login_with_password(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    settings: Settings,
) -> LoginResult:
    """Verify a password, persist its session, then return a short access JWT."""
    user = await db.scalar(select(User).where(User.email == email).with_for_update())
    if user is None or not user.is_active:
        raise InvalidCredentials

    verification = password_service_from_settings(settings).verify_password(
        password, user.password_hash
    )
    if not verification.verified:
        raise InvalidCredentials

    if verification.replacement_hash is not None:
        result = await db.execute(
            update(User)
            .where(User.id == user.id, User.password_hash == user.password_hash)
            .values(password_hash=verification.replacement_hash)
        )
        if result.rowcount != 1:
            await db.rollback()
            raise InvalidCredentials

    try:
        auth_session = AuthSession(user_id=user.id)
        db.add(auth_session)
        await db.flush()
        refresh_token, refresh_record = create_refresh_token(auth_session.id)
        db.add(refresh_record)
        await db.flush()
        expires_in = settings.jwt_access_token_minutes * 60
        access_token = issue_access_token(user.id, auth_session.id, settings=settings)
        await db.commit()
    except BaseException:
        # Preserve the original operational failure even if cleanup also fails.
        try:
            await db.rollback()
        except Exception:
            pass
        raise

    return LoginResult(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        refresh_expires_in=7 * 24 * 60 * 60,
        user=user,
    )
