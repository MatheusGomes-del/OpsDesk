"""JWT access token issuance and cryptographic/structural validation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from jwt import InvalidTokenError

from app.core.config import Settings, get_settings

REQUIRED_CLAIMS = frozenset({"sub", "iss", "aud", "iat", "exp", "jti", "sid"})


class InvalidAccessToken(ValueError):
    """A token failed the public validation contract; contains no token details."""


def _uuid_text(value: UUID | str, field: str) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{field} must be a valid UUID") from None


def issue_access_token(
    user_id: UUID | str,
    session_id: UUID | str,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> str:
    """Sign a minimal access JWT. `now` is injectable for deterministic tests."""
    configured = settings or get_settings()
    issued = now or datetime.now(timezone.utc)
    if issued.tzinfo is None or issued.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    issued = issued.astimezone(timezone.utc).replace(microsecond=0)
    expires = issued + timedelta(minutes=configured.jwt_access_token_minutes)
    claims = {
        "sub": _uuid_text(user_id, "user_id"),
        "iss": configured.jwt_issuer,
        "aud": configured.jwt_audience,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": str(uuid4()),
        "sid": _uuid_text(session_id, "session_id"),
    }
    return jwt.encode(claims, configured.jwt_secret, algorithm="HS256")


def validate_access_token(
    token: str,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> dict[str, object]:
    """Validate signature and contract, returning only verified claims."""
    configured = settings or get_settings()
    if not isinstance(token, str) or not token:
        raise InvalidAccessToken("Invalid access token")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    try:
        claims = jwt.decode(
            token,
            configured.jwt_secret,
            algorithms=["HS256"],
            issuer=configured.jwt_issuer,
            audience=configured.jwt_audience,
            leeway=configured.jwt_clock_skew_seconds,
            options={"require": sorted(REQUIRED_CLAIMS), "verify_iat": True},
        )
        if not isinstance(claims, dict) or set(claims) != REQUIRED_CLAIMS:
            raise InvalidAccessToken("Invalid access token")
        if not all(isinstance(claims[key], str) and claims[key] for key in ("iss", "aud")):
            raise InvalidAccessToken("Invalid access token")
        if claims["aud"] != configured.jwt_audience:
            raise InvalidAccessToken("Invalid access token")
        for key in ("sub", "sid", "jti"):
            if not isinstance(claims[key], str) or not claims[key]:
                raise InvalidAccessToken("Invalid access token")
        _uuid_text(claims["sub"], "sub")
        _uuid_text(claims["sid"], "sid")
        _uuid_text(claims["jti"], "jti")
        for key in ("iat", "exp"):
            if type(claims[key]) is not int:
                raise InvalidAccessToken("Invalid access token")
        if claims["exp"] <= claims["iat"] or claims["iat"] > int(current.timestamp()) + configured.jwt_clock_skew_seconds:
            raise InvalidAccessToken("Invalid access token")
        return claims
    except InvalidAccessToken:
        raise
    except (InvalidTokenError, TypeError, ValueError, OverflowError):
        raise InvalidAccessToken("Invalid access token") from None
