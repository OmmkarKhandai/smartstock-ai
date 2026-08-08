"""Unit tests for password hashing and JWT helpers.

These touch no database and no HTTP — they test the pure functions in
app.core.security directly.
"""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    CLOCK_SKEW_LEEWAY,
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def _token_issued_at(moment: datetime) -> str:
    """Mint a token as if the issuer's clock read `moment`."""
    return jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "tenant_id": str(uuid.uuid4()),
            "role": "admin",
            "iat": moment,
            "exp": moment + timedelta(minutes=settings.access_token_expire_minutes),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def test_hash_is_not_the_plaintext():
    hashed = hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"


def test_same_password_hashes_differently_each_time():
    # A random salt per hash means identical passwords never collide.
    assert hash_password("hunter2") != hash_password("hunter2")


def test_verify_accepts_the_right_password():
    assert verify_password("hunter2", hash_password("hunter2")) is True


def test_verify_rejects_the_wrong_password():
    assert verify_password("hunter3", hash_password("hunter2")) is False


def test_verify_rejects_a_corrupt_hash():
    assert verify_password("hunter2", "not-a-bcrypt-hash") is False


def test_password_over_72_bytes_is_rejected():
    with pytest.raises(ValueError):
        hash_password("a" * 73)


def test_token_round_trips_its_claims():
    user_id, tenant_id = uuid.uuid4(), uuid.uuid4()
    claims = decode_access_token(create_access_token(user_id, tenant_id, "admin"))

    assert claims["sub"] == str(user_id)
    assert claims["tenant_id"] == str(tenant_id)
    assert claims["role"] == "admin"


def test_tampered_signature_is_rejected():
    header, payload, signature = create_access_token(
        uuid.uuid4(), uuid.uuid4(), "staff"
    ).split(".")
    # Flip the FIRST signature character, not the last. A 32-byte HMAC
    # base64url-encodes to 43 characters carrying 258 bits, so the final
    # character has 2 bits the decoder discards — changing it can yield
    # a byte-identical signature and leave the token perfectly valid.
    flipped = ("a" if signature[0] != "a" else "b") + signature[1:]

    with pytest.raises(InvalidTokenError):
        decode_access_token(f"{header}.{payload}.{flipped}")


def test_a_signature_cannot_be_stapled_onto_different_claims():
    """The classic forgery attempt: keep a real signature, swap the claims."""
    staff = create_access_token(uuid.uuid4(), uuid.uuid4(), "staff")
    admin = create_access_token(uuid.uuid4(), uuid.uuid4(), "admin")
    header, _, staff_signature = staff.split(".")
    _, admin_payload, _ = admin.split(".")

    forged = f"{header}.{admin_payload}.{staff_signature}"

    with pytest.raises(InvalidTokenError):
        decode_access_token(forged)


def test_garbage_token_is_rejected():
    with pytest.raises(InvalidTokenError):
        decode_access_token("this is not a jwt")


def test_token_from_a_slightly_fast_clock_is_still_accepted():
    """A verifier whose clock trails the issuer must not reject a fresh token.

    WSL2 resyncs the guest clock to the host and can step it backwards
    by a fraction of a second, which is enough to make a just-issued
    `iat` look like it is in the future.
    """
    ahead = datetime.now(timezone.utc) + (CLOCK_SKEW_LEEWAY / 2)

    claims = decode_access_token(_token_issued_at(ahead))

    assert claims["role"] == "admin"


def test_token_from_an_absurdly_fast_clock_is_rejected():
    """Leeway absorbs drift, but must not accept arbitrary future tokens."""
    far_ahead = datetime.now(timezone.utc) + CLOCK_SKEW_LEEWAY + timedelta(minutes=5)

    with pytest.raises(InvalidTokenError):
        decode_access_token(_token_issued_at(far_ahead))


def test_an_expired_token_is_rejected():
    long_ago = datetime.now(timezone.utc) - timedelta(
        minutes=settings.access_token_expire_minutes + 5
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(_token_issued_at(long_ago))
