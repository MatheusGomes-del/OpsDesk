from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_db_session
from app.modules.auth.models import AuthSession
from app.modules.auth.tokens import InvalidAccessToken, validate_access_token
from app.modules.users.models import User

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedIdentity:
    user: User
    session_id: UUID


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_authenticated_identity(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db_session),
) -> AuthenticatedIdentity:
    """Validate an access token and its active persisted user/session state."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    configured: Settings = request.app.state.settings
    try:
        claims = validate_access_token(credentials.credentials, settings=configured)
        user_id = UUID(str(claims["sub"]))
        session_id = UUID(str(claims["sid"]))
    except (InvalidAccessToken, ValueError, TypeError):
        raise _unauthorized() from None

    statement = (
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            User.id == user_id,
            User.is_active.is_(True),
            AuthSession.id == session_id,
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
        )
    )
    user = await db.scalar(statement)
    if user is None:
        raise _unauthorized()

    return AuthenticatedIdentity(user=user, session_id=session_id)
