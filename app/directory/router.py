"""Accounts, user directory, friendship mirror, and master-DB sync.

The backend holds identity + social graph only — no location, ever. Auth
note: account creation deliberately reuses nothing beyond the existing
identity model (the device's keypairs ARE the credential; possession of the
Ed25519 private key is proven on the mesh at pipeline step 6, and ticket
binding is the existing Phase 5 attestation flow). No passwords.
"""
import logging

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from ..config import get_settings
from . import store
from .store import DuplicateUsername
from .sync import sync_from_master

logger = logging.getLogger(__name__)

router = APIRouter(tags=["directory"])

PUBKEY_PATTERN = r"^[0-9a-fA-F]{64}$"
USERNAME_PATTERN = r"^[a-z0-9_.-]{1,32}$"


class AccountRequest(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN,
                          description="1-32 chars of [a-z0-9_.-] — must fit "
                                      "meshlink-core's 32-byte username cap")
    curve25519_pub: str = Field(pattern=PUBKEY_PATTERN,
                                description="X25519 encryption public key, 64 hex chars")
    ed25519_pub: str = Field(pattern=PUBKEY_PATTERN,
                             description="Ed25519 signing public key (wire sender_key), 64 hex chars")


class UserResponse(BaseModel):
    username: str
    curve25519_pub: str
    ed25519_pub: str
    created_at: int


class FriendshipMirror(BaseModel):
    """Mirror of phone-authoritative friendship state, for directory/recovery.
    The phone remains source of truth; the backend never decides consent."""
    user_a: str = Field(pattern=USERNAME_PATTERN)
    user_b: str = Field(pattern=USERNAME_PATTERN)
    state: str = Field(pattern=r"^(requested|pending|friends|revoked)$")
    a_shares_loc: bool = False
    b_shares_loc: bool = False


@router.post("/account", status_code=201, response_model=UserResponse)
def create_account(req: AccountRequest) -> UserResponse:
    with store.connect_local() as db:
        try:
            user = store.create_user(db, req.username, req.curve25519_pub.lower(),
                                     req.ed25519_pub.lower())
        except DuplicateUsername:
            logger.info("account rejected, username taken: %s", req.username)
            raise HTTPException(status_code=409, detail="username already taken")
    logger.info("account created: %s", req.username)
    return UserResponse(**user)


@router.get("/directory/sync")
def directory_sync(event_id: str | None = None) -> dict:
    """Bulk pull for the node's offline-capable directory cache. `event_id`
    is accepted for forward compatibility but unused — accounts are not
    event-scoped in this schema."""
    with store.connect_local() as db:
        users = store.list_users(db)
    return {"users": users, "count": len(users)}


@router.get("/directory/{username}", response_model=UserResponse)
def resolve_username(username: str) -> UserResponse:
    with store.connect_local() as db:
        user = store.get_user(db, username)
    if user is None:
        raise HTTPException(status_code=404, detail="unknown username")
    return UserResponse(**user)


@router.post("/friendships")
def mirror_friendship(req: FriendshipMirror) -> dict:
    with store.connect_local() as db:
        if store.get_user(db, req.user_a) is None or store.get_user(db, req.user_b) is None:
            raise HTTPException(status_code=404, detail="unknown username")
        return store.upsert_friendship(db, req.user_a, req.user_b, req.state,
                                       req.a_shares_loc, req.b_shares_loc)


@router.get("/friendships/{username}")
def friendships_of(username: str) -> dict:
    with store.connect_local() as db:
        rows = store.friendships_of(db, username)
    return {"friendships": rows, "count": len(rows)}


@router.post("/admin/sync-from-master")
def admin_sync_from_master(authorization: str | None = Header(default=None)) -> dict:
    """NOC button target: pull the live user directory from MASTER_DB_URL
    into the local (node-syncable) DB. Idempotent upsert.

    SECURITY: guarded only by a static bearer token from MESHLINK_ADMIN_TOKEN
    — a stopgap because no NOC auth mechanism exists yet. NEEDS HARDENING
    before any internet-reachable deployment (see docs note)."""
    settings = get_settings()
    if not settings.admin_token:
        raise HTTPException(status_code=503,
                            detail="admin endpoints disabled: MESHLINK_ADMIN_TOKEN unset")
    if authorization != f"Bearer {settings.admin_token}":
        raise HTTPException(status_code=401, detail="invalid admin token")
    if not settings.master_db_url:
        raise HTTPException(status_code=503, detail="MASTER_DB_URL not configured")
    with store.connect_local() as db:
        return sync_from_master(db, settings.master_db_url)
