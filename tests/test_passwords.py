import pytest
from argon2 import PasswordHasher, Type

from app.core.config import Settings
from app.modules.auth.passwords import PasswordInputError, PasswordService


def settings(**overrides: object) -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        jwt_secret="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
        **overrides,
    )


def test_argon2id_hash_verifies_correct_password_and_rejects_wrong_password() -> None:
    service = PasswordService(settings())
    encoded = service.hash_password("synthetic-password")

    assert encoded.startswith("$argon2id$")
    assert service.verify_password("synthetic-password", encoded).verified is True
    assert service.verify_password("wrong-password", encoded).verified is False


def test_same_password_gets_different_salts_and_hashes() -> None:
    service = PasswordService(settings())
    assert service.hash_password("same-password") != service.hash_password("same-password")


@pytest.mark.parametrize("encoded", ["", "not-a-hash", "$argon2id$v=19$m=oops,t=3,p=1$bad$bad"])
def test_malformed_hash_is_rejected_without_library_detail(encoded: str) -> None:
    assert PasswordService(settings()).verify_password("synthetic-password", encoded).verified is False


def test_outdated_hash_is_rehashed_only_after_successful_verification() -> None:
    old_hasher = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1, type=Type.ID)
    old_hash = old_hasher.hash("synthetic-password")
    service = PasswordService(settings())

    verified = service.verify_password("synthetic-password", old_hash)
    assert verified.verified is True
    assert verified.replacement_hash is not None
    assert verified.replacement_hash != old_hash
    assert service.verify_password("synthetic-password", verified.replacement_hash).replacement_hash is None
    assert service.verify_password("wrong-password", old_hash).replacement_hash is None


@pytest.mark.parametrize("password", ["", "x" * 1025])
def test_password_length_limits(password: str) -> None:
    with pytest.raises(PasswordInputError, match="between 1 and 1024"):
        PasswordService(settings()).hash_password(password)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("password_hash_memory_cost_kib", 4096),
        ("password_hash_memory_cost_kib", 262145),
        ("password_hash_time_cost", 0),
        ("password_hash_time_cost", 7),
        ("password_hash_parallelism", 0),
        ("password_hash_parallelism", 5),
        ("password_hash_length", 15),
        ("password_hash_length", 65),
        ("password_hash_salt_length", 15),
        ("password_hash_salt_length", 33),
    ],
)
def test_invalid_password_hash_settings_are_rejected(field: str, value: int) -> None:
    with pytest.raises(ValueError):
        settings(**{field: value})


def test_password_hash_settings_accept_calibrated_values() -> None:
    configured = settings(
        password_hash_memory_cost_kib=32768,
        password_hash_time_cost=2,
        password_hash_parallelism=1,
        password_hash_length=32,
        password_hash_salt_length=16,
    )
    assert configured.password_hash_memory_cost_kib == 32768


def test_password_hash_settings_can_be_overridden_by_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPSDESK_PASSWORD_HASH_MEMORY_COST_KIB", "19456")
    monkeypatch.setenv("OPSDESK_PASSWORD_HASH_TIME_COST", "3")

    configured = settings()

    assert configured.password_hash_memory_cost_kib == 19456
    assert configured.password_hash_time_cost == 3


def test_hash_is_not_exposed_by_public_user_schema() -> None:
    from app.modules.users.schemas import UserRead

    assert "password_hash" not in UserRead.model_fields
