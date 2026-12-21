from datetime import datetime, timezone
from uuid import uuid4

from app.modules.auth.refresh import (
    REFRESH_TOKEN_TTL,
    create_refresh_token,
    hash_refresh_token,
)
from app.modules.auth.schemas import RefreshRequest, RefreshResponse


def test_refresh_token_is_opaque_random_and_only_hash_is_persisted() -> None:
    now = datetime.now(timezone.utc)
    session_id = uuid4()
    first_value, first_record = create_refresh_token(session_id, now=now)
    second_value, second_record = create_refresh_token(session_id, now=now)

    assert len(first_value) >= 43  # token_urlsafe(32): at least 256 random bits
    assert first_value != second_value
    assert first_record.token_hash == hash_refresh_token(first_value)
    assert first_record.token_hash != first_value
    assert first_record.session_id == session_id
    assert first_record.issued_at == now
    assert first_record.expires_at - first_record.issued_at == REFRESH_TOKEN_TTL
    assert second_record.token_hash == hash_refresh_token(second_value)

    request = RefreshRequest(refresh_token=first_value)
    response = RefreshResponse(
        access_token="access-secret-value",
        refresh_token=first_value,
        expires_in=900,
        refresh_expires_in=604800,
    )
    assert first_value not in repr(request)
    assert first_value not in repr(response)
    assert "access-secret-value" not in repr(response)
