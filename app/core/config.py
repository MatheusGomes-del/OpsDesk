from functools import lru_cache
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
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
