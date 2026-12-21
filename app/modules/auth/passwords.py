"""Password hashing operations for the Auth domain."""

from dataclasses import dataclass

from argon2 import PasswordHasher, Type
from argon2.exceptions import (
    HashingError,
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)

from app.core.config import Settings

MIN_PASSWORD_LENGTH = 1
MAX_PASSWORD_LENGTH = 1024


class PasswordInputError(ValueError):
    """Password input violates the service's size contract."""


@dataclass(frozen=True)
class PasswordVerification:
    verified: bool
    replacement_hash: str | None = None


class PasswordService:
    """Hash and verify passwords without exposing library error details."""

    def __init__(self, settings: Settings) -> None:
        self._hasher = PasswordHasher(
            time_cost=settings.password_hash_time_cost,
            memory_cost=settings.password_hash_memory_cost_kib,
            parallelism=settings.password_hash_parallelism,
            hash_len=settings.password_hash_length,
            salt_len=settings.password_hash_salt_length,
            type=Type.ID,
        )

    @staticmethod
    def _validate_password(password: str) -> None:
        if not isinstance(password, str) or not (
            MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH
        ):
            raise PasswordInputError("password must contain between 1 and 1024 characters")

    def hash_password(self, password: str) -> str:
        self._validate_password(password)
        try:
            return self._hasher.hash(password)
        except HashingError as exc:
            raise RuntimeError("password hashing failed") from exc

    def verify_password(self, password: str, encoded_hash: str) -> PasswordVerification:
        self._validate_password(password)
        if not isinstance(encoded_hash, str) or not encoded_hash:
            return PasswordVerification(False)
        try:
            verified = self._hasher.verify(encoded_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return PasswordVerification(False)
        if not verified:
            return PasswordVerification(False)
        try:
            needs_rehash = self._hasher.check_needs_rehash(encoded_hash)
        except (VerificationError, InvalidHashError):
            return PasswordVerification(False)
        return PasswordVerification(
            True,
            self.hash_password(password) if needs_rehash else None,
        )


def password_service_from_settings(settings: Settings) -> PasswordService:
    return PasswordService(settings)
