"""Online-mode API: friend requests, E2EE message relay, sealed location.

This is the internet-primary counterpart of the mesh flows — friend requests
land here first when the phone has connectivity, DM ciphertext is relayed
store-and-forward, and the latest coordinate is served as per-friend sealed
blobs. Everything requires an account bearer token. Realtime push rides the
/online/ws WebSocket; every push has a polling equivalent, so a dropped
socket degrades to polling, never to loss.
"""
import asyncio
import logging

import jwt
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from ..auth.deps import require_auth
from ..auth.security import decode_access_token
from ..directory import store as directory
from ..directory.router import USERNAME_PATTERN
from . import store
from .hub import hub

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/online", tags=["online"])

# Sealed envelopes are small (mesh payloads cap at 321 bytes; base64 of the
# largest online DM stays well under this) — anything bigger is abuse.
CIPHERTEXT_MAX = 16384


class FriendRequestBody(BaseModel):
    to_username: str = Field(pattern=USERNAME_PATTERN)


class MessageBody(BaseModel):
    to_username: str = Field(pattern=USERNAME_PATTERN)
    ciphertext: str = Field(min_length=1, max_length=CIPHERTEXT_MAX)


class AckBody(BaseModel):
    ids: list[str] = Field(max_length=500)


class LocationBlob(BaseModel):
    friend_username: str = Field(pattern=USERNAME_PATTERN)
    ciphertext: str = Field(min_length=1, max_length=CIPHERTEXT_MAX)


class LocationBody(BaseModel):
    blobs: list[LocationBlob] = Field(max_length=500)


# --- friend requests -------------------------------------------------------

@router.post("/friend-requests", status_code=201)
def send_friend_request(body: FriendRequestBody,
                        me: str = Depends(require_auth)) -> dict:
    if body.to_username == me:
        raise HTTPException(status_code=400, detail="cannot friend yourself")
    with directory.connect_local() as db:
        if directory.get_user(db, body.to_username) is None:
            raise HTTPException(status_code=404, detail="unknown username")
        if store.friendship_state(db, me, body.to_username) == "friends":
            raise HTTPException(status_code=409, detail="already friends")
        req = store.create_request(db, me, body.to_username)
    hub.push(body.to_username, {"type": "friend_request", "from_user": me,
                                "created_at": req["created_at"]})
    return req


@router.get("/friend-requests")
def list_friend_requests(me: str = Depends(require_auth)) -> dict:
    with directory.connect_local() as db:
        return store.pending_requests(db, me)


@router.post("/friend-requests/{from_username}/accept")
def accept_friend_request(from_username: str,
                          me: str = Depends(require_auth)) -> dict:
    with directory.connect_local() as db:
        if not store.resolve_request(db, from_username, me, store.ACCEPTED):
            raise HTTPException(status_code=404, detail="no pending request")
        # Preserve share flags if a friendship row already existed (e.g. a
        # revoked pair re-friending).
        flags = {f"{r['user_a']}|{r['user_b']}": r
                 for r in directory.friendships_of(db, me)}
        a, b = (from_username, me) if from_username <= me else (me, from_username)
        prior = flags.get(f"{a}|{b}")
        directory.upsert_friendship(
            db, a, b, "friends",
            prior["a_shares_loc"] if prior else False,
            prior["b_shares_loc"] if prior else False,
        )
        friend = directory.get_user(db, from_username)
    hub.push(from_username, {"type": "friend_accept", "from_user": me})
    return {"friend": friend}


@router.post("/friend-requests/{from_username}/decline")
def decline_friend_request(from_username: str,
                           me: str = Depends(require_auth)) -> dict:
    with directory.connect_local() as db:
        if not store.resolve_request(db, from_username, me, store.DECLINED):
            raise HTTPException(status_code=404, detail="no pending request")
    hub.push(from_username, {"type": "friend_decline", "from_user": me})
    return {"declined": from_username}


# --- E2EE message relay ----------------------------------------------------

@router.post("/messages", status_code=201)
def send_message(body: MessageBody, me: str = Depends(require_auth)) -> dict:
    with directory.connect_local() as db:
        if store.friendship_state(db, me, body.to_username) != "friends":
            raise HTTPException(status_code=403, detail="not friends")
        msg = store.put_message(db, me, body.to_username, body.ciphertext)
    hub.push(body.to_username, {"type": "message", **msg})
    return {"id": msg["id"], "created_at": msg["created_at"]}


@router.get("/messages")
def poll_messages(me: str = Depends(require_auth)) -> dict:
    with directory.connect_local() as db:
        messages = store.inbox(db, me)
    return {"messages": messages, "count": len(messages)}


@router.post("/messages/ack")
def ack_messages(body: AckBody, me: str = Depends(require_auth)) -> dict:
    with directory.connect_local() as db:
        removed = store.ack_messages(db, me, body.ids)
    return {"acked": removed}


# --- sealed location -------------------------------------------------------

@router.put("/location")
def put_location(body: LocationBody, me: str = Depends(require_auth)) -> dict:
    """Replace all of my sealed location blobs. Uploading an empty list stops
    sharing with everyone (that IS the revoke path)."""
    with directory.connect_local() as db:
        stored = store.put_location_blobs(
            db, me, [b.model_dump() for b in body.blobs])
    return {"stored": stored}


@router.get("/location/{owner_username}")
def get_location(owner_username: str, me: str = Depends(require_auth)) -> dict:
    """The blob `owner_username` sealed for me, if they share with me. 404
    otherwise — deliberately identical for 'unknown user', 'not sharing', and
    'never heard of you' (mirrors the mesh's uniform 'Location not
    available')."""
    with directory.connect_local() as db:
        blob = store.get_location_blob(db, owner_username, me)
    if blob is None:
        raise HTTPException(status_code=404, detail="location not available")
    return blob


# --- realtime push ---------------------------------------------------------

@router.websocket("/ws")
async def online_ws(websocket: WebSocket) -> None:
    """Push channel. Auth: `?token=<access JWT>` query param (WebSocket
    headers are awkward from Dart). Inbound frames are ignored except as
    keepalives; all delivery guarantees live in the polling endpoints."""
    token = websocket.query_params.get("token", "")
    try:
        username = decode_access_token(token)["sub"]
    except jwt.InvalidTokenError:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    hub.register(username, websocket, asyncio.get_running_loop())
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.unregister(username, websocket)
