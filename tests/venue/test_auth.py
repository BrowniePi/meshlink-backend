import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ec import (
    SECP256R1, generate_private_key)

from venue import auth
from venue.config import get_settings


def _write_jwks(private_key, kid="key-1"):
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key()))
    jwk.update({"kid": kid, "alg": "ES256", "use": "sig"})
    with open(get_settings().jwks_cache, "w") as fh:
        json.dump({"keys": [jwk]}, fh)


def _token(private_key, kid="key-1", **overrides):
    claims = {"sub": "uuid-1", "aud": "authenticated",
              "exp": int(time.time()) + 300,
              "user_metadata": {"username": "alice"}}
    claims.update(overrides)
    return jwt.encode(claims, private_key, algorithm="ES256",
                      headers={"kid": kid})


def test_jwks_verify_and_username(venue_env):
    key = generate_private_key(SECP256R1())
    _write_jwks(key)
    claims = auth.verify_access_token(_token(key))
    assert auth.username_from_claims(claims) == "alice"


def test_expired_token_rejected(venue_env):
    key = generate_private_key(SECP256R1())
    _write_jwks(key)
    with pytest.raises(auth.AuthError):
        auth.verify_access_token(_token(key, exp=int(time.time()) - 10))


def test_wrong_key_rejected(venue_env):
    key = generate_private_key(SECP256R1())
    other = generate_private_key(SECP256R1())
    _write_jwks(key)
    with pytest.raises(auth.AuthError):
        auth.verify_access_token(_token(other))


def test_no_cached_jwks(venue_env):
    key = generate_private_key(SECP256R1())
    with pytest.raises(auth.AuthError, match="JWKS"):
        auth.verify_access_token(_token(key))


def test_hs256_fallback(venue_env):
    token = jwt.encode(
        {"sub": "uuid-1", "aud": "authenticated",
         "exp": int(time.time()) + 300,
         "user_metadata": {"username": "bob"}},
        "test-hs256-secret", algorithm="HS256")
    claims = auth.verify_access_token(token)
    assert auth.username_from_claims(claims) == "bob"


def test_username_missing(venue_env):
    with pytest.raises(auth.AuthError, match="username"):
        auth.username_from_claims({"sub": "uuid-1"})
