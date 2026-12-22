"""Controlled user provisioning operations."""

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.auth.passwords import password_service_from_settings
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate

# Transaction-scoped PostgreSQL advisory lock serializes all first-admin
# attempts across processes without adding schema or holding a table lock.
FIRST_ADMIN_LOCK_KEY = 0x4F50534445534B


class UserAlreadyExists(ValueError):
    """An account with the requested normalized email already exists."""


class AdministratorAlreadyProvisioned(ValueError):
    """Initial provisioning is closed because the database is not empty."""


async def provision_first_administrator(
    db: AsyncSession,
    *,
    name: str,
    email: str,
    password: str,
    settings: Settings,
) -> User:
    """Create the first admin atomically; never promote an existing account."""
    input_data = UserCreate(name=name, email=email, password=password)
    password_hash = password_service_from_settings(settings).hash_password(
        input_data.password
    )

    async with db.begin():
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": FIRST_ADMIN_LOCK_KEY},
        )
        existing_user = await db.scalar(
            select(User.id).where(User.email == input_data.email).limit(1)
        )
        if existing_user is not None:
            raise UserAlreadyExists

        existing_account = await db.scalar(select(User.id).limit(1))
        if existing_account is not None:
            raise AdministratorAlreadyProvisioned

        administrator = User(
            name=input_data.name,
            email=input_data.email,
            password_hash=password_hash,
            role="admin",
        )
        db.add(administrator)
        await db.flush()

    return administrator
