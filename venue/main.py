"""Venue-local backend API (Supabase-shaped).

Online: transparent pass-through proxy to the real Supabase project.
Offline: serves the store-and-forward subset from SQLite and queues writes.

Run: uvicorn venue.main:app --host 0.0.0.0 --port 8000
"""
import logging
import time
import uuid
from contextlib import asynccontextmanager

import httpx
import jwt as pyjwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from . import auth, db as venue_db, domain, heartbeat as hb_model, noc
from .config import get_settings
from .sync import SyncWorker

logger = logging.getLogger(__name__)

# Hop-by-hop headers stripped from proxied responses.
_HOP_HEADERS = {"connection", "keep-alive", "transfer-encoding", "content-length",
                "content-encoding", "te", "trailer", "upgrade"}

# Paths that must NEVER be proxied upstream, even with a healthy uplink.
#
# The NOC portal only exists here, so proxying it would 404 against Supabase.
# Heartbeats are subtler: they have to land in the local mirror in both modes
# or the portal goes blank the moment the venue comes online. They still reach
# the cloud — through the outbox, like every other local write.
_LOCAL_ONLY_PREFIXES = ("/noc", "/api/", "/admin/", "/heartbeat",
                        "/rest/v1/heartbeats")


def _is_local_only(path: str) -> bool:
    return path == "/noc" or path.startswith(_LOCAL_ONLY_PREFIXES)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    settings = get_settings()
    app.state.db = venue_db.connect(settings.db_path)
    app.state.worker = SyncWorker(app.state.db)
    app.state.worker.start()
    yield
    app.state.worker.stop()


app = FastAPI(lifespan=_lifespan)
# Mounted before the catch-all so /noc, /api and /admin resolve to real routes.
app.include_router(noc.router)


def _error(status: int, message: str) -> JSONResponse:
    # PostgREST-style error body so clients parse one shape everywhere.
    return JSONResponse({"code": f"PT{status}", "message": message},
                        status_code=status)


def _me(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise domain.VenueError(401, "missing bearer token")
    try:
        claims = auth.verify_access_token(header[7:])
        return auth.username_from_claims(claims)
    except auth.AuthError as exc:
        raise domain.VenueError(401, str(exc)) from exc


async def _proxy(request: Request) -> Response:
    """Transparent pass-through to Supabase while the uplink is healthy."""
    settings = get_settings()
    body = await request.body()
    headers = {k: v for k, v in request.headers.items()
               if k.lower() not in ("host", "content-length")}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            upstream = await client.request(
                request.method,
                f"{settings.supabase_url}{request.url.path}",
                params=request.url.query, content=body, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("pass-through failed, flipping offline: %s", exc)
        request.app.state.worker.online = False
        return _error(503, "venue uplink lost, retry")
    return Response(
        content=upstream.content, status_code=upstream.status_code,
        headers={k: v for k, v in upstream.headers.items()
                 if k.lower() not in _HOP_HEADERS})


@app.middleware("http")
async def route_online_or_local(request: Request, call_next):
    if request.url.path == "/health" or _is_local_only(request.url.path):
        return await call_next(request)
    if request.app.state.worker.online:
        return await _proxy(request)
    try:
        return await call_next(request)
    except domain.VenueError as exc:  # raised by dependencies in handlers
        return _error(exc.status, exc.message)


@app.get("/health")
def health(request: Request) -> dict:
    return {"status": "ok", "mode": "online" if request.app.state.worker.online
            else "offline", "outbox": request.app.state.db.execute(
                "SELECT COUNT(*) FROM outbox").fetchone()[0]}


# --- offline handlers (Supabase-shaped) --------------------------------------

_RPC_HANDLERS = {
    "send_friend_request": lambda db, me, b: domain.send_friend_request(
        db, me, b["to_username"]),
    "get_friend_requests": lambda db, me, b: domain.get_friend_requests(db, me),
    "accept_friend_request": lambda db, me, b: domain.accept_friend_request(
        db, me, b["from_username"]),
    "decline_friend_request": lambda db, me, b: domain.decline_friend_request(
        db, me, b["from_username"]),
    "send_message": lambda db, me, b: domain.send_message(
        db, me, b["to_username"], b["ciphertext"]),
    "ack_messages": lambda db, me, b: domain.ack_messages(db, me, b["ids"]),
    "put_location_blobs": lambda db, me, b: domain.put_location_blobs(
        db, me, b["blobs"]),
    "get_location": lambda db, me, b: domain.get_location(
        db, me, b["owner_username"]),
    "mirror_friendship": lambda db, me, b: domain.mirror_friendship(
        db, me, b["user_a"], b["user_b"], b["state"],
        b.get("a_shares_loc", False), b.get("b_shares_loc", False)),
}


@app.post("/rest/v1/rpc/{fn}")
async def rpc(fn: str, request: Request):
    db = request.app.state.db
    try:
        body = await request.json() if await request.body() else {}
    except ValueError:
        return _error(400, "invalid json")
    try:
        if fn == "username_available":
            return domain.username_available(db, body.get("name", ""))
        handler = _RPC_HANDLERS.get(fn)
        if handler is None:
            return _error(404, f"unknown function {fn}")
        return handler(db, _me(request), body)
    except domain.VenueError as exc:
        return _error(exc.status, exc.message)
    except KeyError as exc:
        return _error(400, f"missing field {exc}")


@app.get("/rest/v1/relay_messages")
def rest_relay_messages(request: Request):
    try:
        return domain.inbox(request.app.state.db, _me(request))
    except domain.VenueError as exc:
        return _error(exc.status, exc.message)


@app.get("/rest/v1/friendships")
def rest_friendships(request: Request):
    try:
        return domain.friendships_of(request.app.state.db, _me(request))
    except domain.VenueError as exc:
        return _error(exc.status, exc.message)


@app.get("/rest/v1/directory")
def rest_directory(request: Request):
    username = request.query_params.get("username", "")
    only = username[3:] if username.startswith("eq.") else None
    return domain.directory(request.app.state.db, only)


@app.get("/rest/v1/profiles")
def rest_profiles(request: Request):
    # Nodes only ever need the directory columns; serve the same rows.
    return rest_directory(request)


@app.get("/rest/v1/events")
def rest_events(request: Request):
    return domain.list_events(request.app.state.db)


@app.post("/heartbeat", status_code=201)
async def ingest_heartbeat(request: Request):
    """Node telemetry ingest — the flat v2 body in heartbeat-payload.md.

    Deployed nodes post this shape and never retry, so validation stays
    lenient about unknown fields and the response body is irrelevant to them:
    any 2xx counts as delivered.
    """
    try:
        body = await request.json()
    except ValueError:
        return _error(400, "invalid json")
    try:
        beat = hb_model.Heartbeat.model_validate(body)
    except ValueError as exc:
        return _error(422, f"invalid heartbeat: {exc}")
    payload = beat.model_dump(exclude_none=True)
    received_at = domain.record_heartbeat(
        request.app.state.db, beat.node_id, payload,
        get_settings().heartbeat_retain_per_node)
    return JSONResponse({**payload, "received_at": received_at},
                        status_code=201)


@app.post("/rest/v1/heartbeats", status_code=201)
async def rest_heartbeats(request: Request):
    """Cloud-shaped ingest: {node_id, payload}. Same store-and-forward path."""
    try:
        body = await request.json()
    except ValueError:
        return _error(400, "invalid json")
    domain.record_heartbeat(request.app.state.db,
                            str(body.get("node_id", "unknown")),
                            body.get("payload", {}),
                            get_settings().heartbeat_retain_per_node)
    return Response(status_code=201)


# --- offline attestation (requires the organiser key on the venue box) -------

def _organiser_key() -> Ed25519PrivateKey | None:
    hex_seed = get_settings().organiser_key_hex
    if not hex_seed:
        return None
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(hex_seed))


@app.get("/functions/v1/attestation-public-key")
def attestation_public_key():
    key = _organiser_key()
    if key is None:
        return _error(503, "offline and no organiser key on this venue")
    from cryptography.hazmat.primitives.serialization import (
        Encoding, PublicFormat)
    pub = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return {"public_key": pub.hex(), "key_algorithm": "Ed25519",
            "jwt_algorithm": "EdDSA"}


@app.post("/functions/v1/tickets", status_code=201)
async def offline_ticket(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return _error(400, "invalid json")
    event_id = body.get("event_id", "")
    buyer_pubkey = body.get("buyer_pubkey", "").lower()
    if not 1 <= len(event_id) <= 25 or len(buyer_pubkey) != 64:
        return _error(422, "invalid request")
    now = int(time.time())
    ticket = {"ticket_id": uuid.uuid4().hex, "event_id": event_id,
              "buyer_pubkey": buyer_pubkey, "issued_at": now,
              "expires_at": now + 86400}
    domain.create_ticket(request.app.state.db, ticket)
    return ticket


@app.post("/functions/v1/attestation-token")
async def offline_attestation_token(request: Request):
    key = _organiser_key()
    if key is None:
        return _error(503, "offline and no organiser key on this venue")
    try:
        body = await request.json()
    except ValueError:
        return _error(400, "invalid json")
    ticket = domain.get_ticket(request.app.state.db, body.get("ticket_id", ""))
    if ticket is None:
        return _error(404, "ticket not found")
    now = int(time.time())
    device_pubkey = body.get("device_pubkey", "").lower()
    if ticket["event_id"] != body.get("event_id"):
        return _error(403, "ticket is for a different event")
    if ticket["expires_at"] <= now:
        return _error(403, "ticket expired")
    if ticket["buyer_pubkey"] != device_pubkey:
        return _error(403, "device public key does not match the ticket buyer")
    token = pyjwt.encode(
        {"sub": device_pubkey, "eid": ticket["event_id"], "iat": now,
         "exp": ticket["expires_at"]},
        key, algorithm="EdDSA")
    # Log it: the NOC audit panel and the cloud attestations table both expect
    # every issued token to be accounted for, including ones issued offline.
    domain.record_attestation(request.app.state.db, {
        "ticket_id": ticket["ticket_id"], "event_id": ticket["event_id"],
        "device_pubkey": device_pubkey, "token": token,
        "token_bytes": len(token.encode()), "issued_at": now,
        "expires_at": ticket["expires_at"]})
    return {"token": token, "expires_at": ticket["expires_at"]}


# --- everything else ----------------------------------------------------------

@app.api_route("/{path:path}",
               methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def offline_fallthrough(path: str):
    # Auth (signup/login/refresh) and anything not mirrored locally needs the
    # real Supabase — phones fall back to mesh-only until the uplink returns.
    return _error(503, "venue is offline; this operation needs the uplink")
