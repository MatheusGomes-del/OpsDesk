from sqlalchemy.orm import configure_mappers
from pydantic import ValidationError
import pytest

from app.db.base import Base
from app.modules.auth.models import AuthRefreshToken, AuthSession
from app.modules.users.models import User
from app.modules.users.schemas import UserCreate, UserRead, UserStatusUpdate


def test_users_auth_models_are_registered_with_expected_schema() -> None:
    configure_mappers()

    assert set(Base.metadata.tables) == {
        "users",
        "auth_sessions",
        "auth_refresh_tokens",
    }

    users = Base.metadata.tables["users"]
    sessions = Base.metadata.tables["auth_sessions"]
    refresh_tokens = Base.metadata.tables["auth_refresh_tokens"]

    assert users.c.id.primary_key and not users.c.id.nullable
    assert users.c.email.unique is None  # Uniqueness is named by table constraint.
    assert users.c.role.default.arg == "user"
    assert users.c.role.server_default is not None
    assert users.c.is_active.default.arg is True
    assert users.c.is_active.server_default is not None
    assert {
        constraint.name
        for constraint in users.constraints
        if constraint.name is not None
    } == {"ck_users_role", "uq_users_email"}

    assert {
        constraint.name
        for constraint in refresh_tokens.constraints
        if constraint.name is not None
    } == {"uq_auth_refresh_tokens_token_hash"}
    assert {
        index.name for index in sessions.indexes
    } == {"ix_auth_sessions_user_id"}
    assert {index.name for index in refresh_tokens.indexes} == {
        "ix_auth_refresh_tokens_session_id",
        "ix_auth_refresh_tokens_expires_at",
    }

    session_fks = {fk.target_fullname: fk.ondelete for fk in sessions.foreign_keys}
    assert session_fks == {"users.id": "CASCADE"}
    token_fks = {fk.target_fullname: fk.ondelete for fk in refresh_tokens.foreign_keys}
    assert token_fks == {
        "auth_sessions.id": "CASCADE",
        "auth_refresh_tokens.id": "SET NULL",
    }

    assert AuthSession.user.property.mapper.class_ is User
    assert AuthSession.refresh_tokens.property.mapper.class_ is AuthRefreshToken
    assert AuthSession.refresh_tokens.property.back_populates == "session"
    assert "delete-orphan" in AuthSession.refresh_tokens.property.cascade
    assert AuthRefreshToken.session.property.back_populates == "refresh_tokens"


def test_user_schemas_validate_and_do_not_expose_input_password_in_repr() -> None:
    user = UserCreate(
        name="  Ops User  ", email=" OPS@EXAMPLE.COM ", password="secret-value"
    )

    assert user.name == "Ops User"
    assert user.email == "ops@example.com"
    assert "secret-value" not in repr(user)
    assert "role" not in UserCreate.model_fields
    with pytest.raises(ValidationError):
        UserCreate(
            name="Attacker", email="attacker@example.test", password="secret-value",
            role="admin",
        )
    assert UserStatusUpdate(is_active=False).is_active is False
    assert UserRead.model_config["from_attributes"] is True
    assert "password_hash" not in UserRead.model_fields


def test_user_persistence_field_is_hash_only() -> None:
    from app.core.config import Settings
    from app.modules.auth.passwords import PasswordService

    service = PasswordService(
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
            jwt_secret="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            jwt_issuer="opsdesk-test",
            jwt_audience="opsdesk-api-test",
        )
    )
    password = "synthetic-test-password"
    user = User(
        name="Test User",
        email="test@example.com",
        password_hash=service.hash_password(password),
    )

    assert user.password_hash != password
    assert user.password_hash.startswith("$argon2id$")
