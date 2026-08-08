"""Unit tests for password hashing and JWT helpers.

These touch no database and no HTTP — they test the pure functions in
app.core.security directly.
"""

import uuid

import pytest

from app.core.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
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


def test_tampered_token_is_rejected():
    token = create_access_token(uuid.uuid4(), uuid.uuid4(), "staff")
    # Flip the final character of the signature.
    tampered = token[:-1] + ("a" if token[-1] != "a" else "b")

    with pytest.raises(InvalidTokenError):
        decode_access_token(tampered)


def test_garbage_token_is_rejected():
    with pytest.raises(InvalidTokenError):
        decode_access_token("this is not a jwt")
