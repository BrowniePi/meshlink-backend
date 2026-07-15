"""Offline verification of Supabase access JWTs.

New Supabase projects sign access tokens with asymmetric keys published at
/auth/v1/.well-known/jwks.json; the sync worker caches that document to disk
so verification keeps working with no uplink. Legacy projects that still use
the shared HS256 secret can set VENUE_SUPABASE_JWT_SECRET instead.
"""
import json
import logging
import os

import jwt

from .config import get_settings

logger = logging.getLogger(__name__)

_ASYMMETRIC_ALGS = ["ES256", "RS256", "EdDSA"]


class AuthError(Exception):
    pass


def refresh_jwks(client) -> None:
    """Fetch and cache the JWKS. Called by the sync worker while online."""
    settings = get_settings()
    resp = client.get(f"{settings.supabase_url}/auth/v1/.well-known/jwks.json",
                      headers={"apikey": settings.anon_key}, timeout=10)
    resp.raise_for_status()
    os.makedirs(os.path.dirname(settings.jwks_cache) or ".", exist_ok=True)
    with open(settings.jwks_cache, "w") as fh:
        fh.write(resp.text)


def _cached_jwks() -> dict | None:
    try:
        with open(get_settings().jwks_cache) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def verify_access_token(token: str) -> dict:
    """Return the verified claims or raise AuthError."""
    settings = get_settings()
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise AuthError(f"malformed token: {exc}") from exc

    if header.get("alg") == "HS256":
        if not settings.jwt_secret:
            raise AuthError("HS256 token but VENUE_SUPABASE_JWT_SECRET unset")
        try:
            return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                              audience="authenticated")
        except jwt.InvalidTokenError as exc:
            raise AuthError(str(exc)) from exc

    jwks = _cached_jwks()
    if not jwks:
        raise AuthError("no cached JWKS; venue has never synced")
    kid = header.get("kid")
    for entry in jwks.get("keys", []):
        if kid is not None and entry.get("kid") != kid:
            continue
        try:
            key = jwt.PyJWK(entry).key
            return jwt.decode(token, key, algorithms=_ASYMMETRIC_ALGS,
                              audience="authenticated")
        except jwt.InvalidTokenError as exc:
            raise AuthError(str(exc)) from exc
    raise AuthError("no matching JWKS key")


def username_from_claims(claims: dict) -> str:
    username = (claims.get("user_metadata") or {}).get("username")
    if not username:
        raise AuthError("token has no username metadata")
    return username
