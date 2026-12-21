from typing import Annotated

from fastapi import APIRouter, Depends

from app.modules.auth.dependencies import AuthenticatedIdentity, get_authenticated_identity
from app.modules.users.schemas import UserRead

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=UserRead)
async def read_authenticated_user(
    identity: Annotated[AuthenticatedIdentity, Depends(get_authenticated_identity)],
) -> UserRead:
    return UserRead.model_validate(identity.user)
