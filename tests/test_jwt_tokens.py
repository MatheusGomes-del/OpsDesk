from __future__ import annotations

import base64
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.modules.auth.tokens import InvalidAccessToken, issue_access_token, validate_access_token

SECRET = base64.urlsafe_b64encode(b"a" * 32).decode().rstrip("=")
NOW = datetime.now(timezone.utc).replace(microsecond=0)


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "test",
        "database_url": "postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        "jwt_secret": SECRET,
        "jwt_issuer": "https://opsdesk.example.test",
        "jwt_audience": "opsdesk-api",
    }
    values.update(overrides)
    return Settings(**values)


def raw_token(claims: dict[str, object], *, secret: str = SECRET, algorithm: str = "HS256") -> str:
    return jwt.encode(claims, secret, algorithm=algorithm)


def base_claims() -> dict[str, object]:
    return {
        "sub": str(uuid4()),
        "iss": "https://opsdesk.example.test",
        "aud": "opsdesk-api",
        "iat": int(NOW.timestamp()),
        "exp": int((NOW + timedelta(minutes=15)).timestamp()),
        "jti": str(uuid4()),
        "sid": str(uuid4()),
    }


def test_issue_and_validate_access_token() -> None:
    configured = settings()
    user_id, session_id = uuid4(), uuid4()
    token = issue_access_token(user_id, session_id, settings=configured, now=NOW)

    claims = validate_access_token(token, settings=configured, now=NOW)
    assert claims["sub"] == str(user_id)
    assert claims["sid"] == str(session_id)
    assert claims["iss"] == configured.jwt_issuer
    assert claims["aud"] == configured.jwt_audience
    assert claims["jti"]
    assert claims["exp"] - claims["iat"] == 900


def test_default_ttl_is_fifteen_minutes() -> None:
    token = issue_access_token(uuid4(), uuid4(), settings=settings(), now=NOW)
    payload = jwt.decode(token, options={"verify_signature": False})
    assert payload["exp"] - payload["iat"] == 15 * 60


def test_expired_token_is_rejected() -> None:
    claims = base_claims()
    claims["iat"] = int((NOW - timedelta(minutes=20)).timestamp())
    claims["exp"] = int((NOW - timedelta(minutes=5)).timestamp())
    with pytest.raises(InvalidAccessToken, match="^Invalid access token$"):
        validate_access_token(raw_token(claims), settings=settings())


def test_future_issued_at_is_rejected() -> None:
    claims = base_claims()
    claims["iat"] = int((NOW + timedelta(minutes=5)).timestamp())
    claims["exp"] = int((NOW + timedelta(minutes=20)).timestamp())
    with pytest.raises(InvalidAccessToken):
        validate_access_token(raw_token(claims), settings=settings(), now=NOW)


@pytest.mark.parametrize("mutation", ["signature", "wrong_secret"])
def test_signature_failures_are_rejected(mutation: str) -> None:
    configured = settings()
    token = issue_access_token(uuid4(), uuid4(), settings=configured, now=NOW)
    if mutation == "signature":
        head, body, signature = token.split(".")
        token = f"{head}.{body}.{('A' if signature[0] != 'A' else 'B')}{signature[1:]}"
    else:
        configured = settings(jwt_secret=base64.urlsafe_b64encode(b"b" * 32).decode().rstrip("="))
    with pytest.raises(InvalidAccessToken):
        validate_access_token(token, settings=configured, now=NOW)


@pytest.mark.parametrize(
    "claims",
    [
        {**base_claims(), "iss": "wrong-issuer"},
        {**base_claims(), "aud": "wrong-audience"},
    ],
)
def test_wrong_issuer_or_audience_is_rejected(claims: dict[str, object]) -> None:
    with pytest.raises(InvalidAccessToken):
        validate_access_token(raw_token(claims), settings=settings(), now=NOW)


@pytest.mark.parametrize("missing", ["sub", "iss", "aud", "iat", "exp", "jti", "sid"])
def test_each_required_claim_is_required(missing: str) -> None:
    claims = base_claims()
    del claims[missing]
    with pytest.raises(InvalidAccessToken):
        validate_access_token(raw_token(claims), settings=settings(), now=NOW)


@pytest.mark.parametrize(
    ("claim", "value"),
    [
        ("sub", 7), ("aud", ["opsdesk-api"]), ("iat", True),
        ("iat", "now"), ("exp", 7.5), ("jti", 8), ("sid", None),
        ("sub", "not-a-uuid"), ("jti", "not-a-uuid"), ("sid", "not-a-uuid"),
    ],
)
def test_invalid_claim_types_and_values_are_rejected(claim: str, value: object) -> None:
    claims = base_claims()
    claims[claim] = value
    with pytest.raises(InvalidAccessToken):
        validate_access_token(raw_token(claims), settings=settings(), now=NOW)


def test_alg_none_and_unexpected_algorithm_are_rejected() -> None:
    claims = base_claims()
    with pytest.raises(InvalidAccessToken):
        validate_access_token(jwt.encode(claims, key=None, algorithm="none"), settings=settings())
    with pytest.raises(InvalidAccessToken):
        unexpected_algorithm_token = raw_token(
            claims,
            secret=base64.urlsafe_b64encode(b"c" * 48).decode().rstrip("="),
            algorithm="HS384",
        )
        validate_access_token(unexpected_algorithm_token, settings=settings())


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b.c", "eyJhbGciOiJIUzI1NiJ9.!.!"])
def test_malformed_token_is_rejected(token: str) -> None:
    with pytest.raises(InvalidAccessToken, match="^Invalid access token$"):
        validate_access_token(token, settings=settings())


@pytest.mark.parametrize("session_id", ["", "not-a-uuid"])
def test_invalid_session_identifier_cannot_be_issued(session_id: str) -> None:
    with pytest.raises(ValueError, match="session_id must be a valid UUID"):
        issue_access_token(uuid4(), session_id, settings=settings(), now=NOW)


@pytest.mark.parametrize(
    "overrides",
    [
        {"jwt_secret": "weak"},
        {"jwt_secret": "A" * 42},
        {"jwt_algorithm": "HS384"},
        {"jwt_issuer": ""},
        {"jwt_audience": ""},
        {"jwt_access_token_minutes": 0},
        {"jwt_clock_skew_seconds": -1},
    ],
)
def test_missing_or_invalid_jwt_configuration_is_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        settings(**overrides)


def test_missing_jwt_configuration_fails_without_showing_received_secret() -> None:
    with pytest.raises(ValidationError) as error:
        Settings(
            _env_file=None,
            app_env="test",
            database_url="postgresql+psycopg://opsdesk:example@localhost/opsdesk",
        )
    assert "jwt_secret" in str(error.value)
    assert SECRET not in str(error.value)


def test_settings_repr_does_not_expose_jwt_secret() -> None:
    assert SECRET not in repr(settings())


def test_invalid_token_error_and_logs_do_not_expose_token_or_secret(caplog: pytest.LogCaptureFixture) -> None:
    configured = settings()
    token = issue_access_token(uuid4(), uuid4(), settings=configured, now=NOW)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(InvalidAccessToken) as error:
        validate_access_token(token[:-1] + ("A" if token[-1] != "A" else "B"), settings=configured)
    logging.getLogger("opsdesk.auth").warning("Access token rejected: %s", error.value)
    assert token not in caplog.text
    assert SECRET not in caplog.text
    assert token not in str(error.value)
    assert SECRET not in str(error.value)
