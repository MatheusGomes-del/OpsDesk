from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.users.schemas import UserRead


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)

    def __repr__(self) -> str:
        return f"LoginRequest(email={self.email!r}, password=<redacted>)"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if "@" not in normalized or normalized.startswith("@") or normalized.endswith("@"):
            raise ValueError("email must be a valid email address")
        return normalized


class LoginResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int = Field(gt=0)
    refresh_expires_in: int = Field(gt=0)
    user: UserRead

    def __repr__(self) -> str:
        return (
            "LoginResponse(access_token=<redacted>, refresh_token=<redacted>, "
            f"expires_in={self.expires_in}, refresh_expires_in={self.refresh_expires_in})"
        )


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=40, max_length=256)

    def __repr__(self) -> str:
        return "RefreshRequest(refresh_token=<redacted>)"


class RefreshResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int = Field(gt=0)
    refresh_expires_in: int = Field(gt=0)

    def __repr__(self) -> str:
        return (
            "RefreshResponse(access_token=<redacted>, refresh_token=<redacted>, "
            f"expires_in={self.expires_in}, refresh_expires_in={self.refresh_expires_in})"
        )
