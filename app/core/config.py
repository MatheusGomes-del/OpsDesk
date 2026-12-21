from functools import lru_cache
import base64
import binascii
import re
from typing import Literal

from pydantic import Field, PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: Literal["development", "test", "production"]
    app_name: str = "OpsDesk"
    database_url: PostgresDsn
    db_pool_recycle: int = Field(default=1800, ge=1)
    password_hash_memory_cost_kib: int = Field(default=32768, ge=8192, le=262144)
    password_hash_time_cost: int = Field(default=2, ge=1, le=6)
    password_hash_parallelism: int = Field(default=1, ge=1, le=4)
    password_hash_length: int = Field(default=32, ge=16, le=64)
    password_hash_salt_length: int = Field(default=16, ge=16, le=32)
    jwt_secret: str = Field(repr=False)
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = Field(min_length=1, max_length=200)
    jwt_audience: str = Field(min_length=1, max_length=200)
    jwt_access_token_minutes: int = Field(default=15, ge=1, le=60)
    jwt_clock_skew_seconds: int = Field(default=0, ge=0, le=60)

    @field_validator("jwt_secret")
    @classmethod
    def require_strong_urlsafe_secret(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,}", value):
            raise ValueError("jwt_secret must be a URL-safe base64 secret with at least 256 random bits")
        try:
            decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        except (binascii.Error, ValueError):
            raise ValueError("jwt_secret must be a valid URL-safe base64 secret") from None
        if len(decoded) < 32:
            raise ValueError("jwt_secret must contain at least 32 decoded bytes")
        return value

    @field_validator("database_url")
    @classmethod
    def require_async_psycopg_driver(cls, value: PostgresDsn) -> PostgresDsn:
        if value.scheme != "postgresql+psycopg":
            raise ValueError("database_url must use postgresql+psycopg")
        return value

    model_config = SettingsConfigDict(
        env_prefix="OPSDESK_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
