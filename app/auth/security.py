"""Password hashing, opaque tokens, and EdDSA access tokens for accounts.

Access tokens reuse the organiser Ed25519 signing key (attestation/keys.py) so
nodes and the backend share one verification key — there is no second keypair
to manage. Opaque email/refresh tokens are random 32-byte secrets; only their
SHA-256 hash is persisted, so a DB leak never yields a usable token.
"""
import hashlib
import secrets
import time

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

from ..attestation.keys import load_or_generate_key
from ..config import get_settings

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hash_: str, password: str) -> bool:
    try:
        return _hasher.verify(hash_, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def new_opaque_token() -> tuple[str, str]:
    """Return (raw, sha256_hex). The raw secret is emailed/returned to the
    caller; only the hash is stored so possession can be checked without the
    DB ever holding a usable token."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_access_token(username: str) -> tuple[str, int]:
    """Mint a short-lived EdDSA access JWT for an account. Returns (jwt, exp).
    Claims: sub=username, typ="access", iat, exp."""
    now = int(time.time())
    exp = now + get_settings().access_token_ttl_s
    claims = {"sub": username, "typ": "access", "iat": now, "exp": exp}
    token = jwt.encode(claims, load_or_generate_key(), algorithm="EdDSA")
    return token, exp


def decode_access_token(token: str) -> dict:
    """Verify an access JWT against the organiser public key. Raises
    jwt.InvalidTokenError on a bad signature, expiry, or wrong token type."""
    claims = jwt.decode(
        token,
        load_or_generate_key().public_key(),
        algorithms=["EdDSA"],
    )
    if claims.get("typ") != "access":
        raise jwt.InvalidTokenError("not an access token")
    return claims
