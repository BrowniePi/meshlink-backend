"""Bearer-token auth dependency for account-scoped endpoints."""
import jwt
from fastapi import Header, HTTPException

from .security import decode_access_token


def require_auth(authorization: str | None = Header(default=None)) -> str:
    """Parse `Authorization: Bearer <jwt>`, verify it, and return the account
    username. 401 on any missing/invalid/expired token."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    try:
        claims = decode_access_token(token)
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="invalid or expired token")
    return claims["sub"]
