from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_db_session
from app.modules.auth.dependencies import AuthenticatedIdentity, get_authenticated_identity
from app.modules.auth.logout import InvalidLogoutSession, revoke_authenticated_session
from app.modules.auth.refresh import InvalidRefreshCredentials, rotate_refresh_token
from app.modules.auth.schemas import LoginRequest, LoginResponse, RefreshRequest, RefreshResponse
from app.modules.auth.service import InvalidCredentials, login_with_password
from app.modules.users.schemas import UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
async def login(
    credentials: LoginRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> LoginResponse:
    settings: Settings = request.app.state.settings
    try:
        result = await login_with_password(
            db,
            email=credentials.email,
            password=credentials.password,
            settings=settings,
        )
    except InvalidCredentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

    return LoginResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
        refresh_expires_in=result.refresh_expires_in,
        user=UserRead.model_validate(result.user),
    )


@router.post("/refresh", response_model=RefreshResponse)
async def refresh(
    credentials: RefreshRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> RefreshResponse:
    settings: Settings = request.app.state.settings
    try:
        result = await rotate_refresh_token(
            db,
            credentials.refresh_token,
            settings=settings,
        )
    except InvalidRefreshCredentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

    return RefreshResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        expires_in=result.expires_in,
        refresh_expires_in=result.refresh_expires_in,
    )


@router.get("/me", response_model=UserRead)
async def read_authenticated_user(
    identity: Annotated[AuthenticatedIdentity, Depends(get_authenticated_identity)],
) -> UserRead:
    return UserRead.model_validate(identity.user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    identity: Annotated[AuthenticatedIdentity, Depends(get_authenticated_identity)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response:
    try:
        await revoke_authenticated_session(
            db,
            user_id=identity.user.id,
            session_id=identity.session_id,
        )
    except InvalidLogoutSession:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
