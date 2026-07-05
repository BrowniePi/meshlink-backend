import time
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..db import connect

router = APIRouter(prefix="/heartbeat", tags=["heartbeat"])

# This is deliberately the ONLY node-to-internet channel in the system: a
# monitoring side-channel. Mesh message traffic never leaves the local network.


class Heartbeat(BaseModel):
    node_id: str = Field(min_length=1, max_length=64)
    uptime_s: int = Field(ge=0)
    connected_phone_count: int = Field(ge=0)
    zone_id: int = Field(ge=0, le=0xFFFF)  # uint16, matches message format
    batman_peer_count: int = Field(ge=0)


class StoredHeartbeat(Heartbeat):
    received_at: int


@router.post("", status_code=201, response_model=StoredHeartbeat)
def ingest(hb: Heartbeat) -> StoredHeartbeat:
    received_at = int(time.time())
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO heartbeats (node_id, uptime_s, connected_phone_count,"
            " zone_id, batman_peer_count, received_at) VALUES (?, ?, ?, ?, ?, ?)",
            (hb.node_id, hb.uptime_s, hb.connected_phone_count,
             hb.zone_id, hb.batman_peer_count, received_at),
        )
    return StoredHeartbeat(**hb.model_dump(), received_at=received_at)


@router.get("/{node_id}/latest", response_model=StoredHeartbeat)
def latest(node_id: str) -> StoredHeartbeat:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT node_id, uptime_s, connected_phone_count, zone_id,"
            " batman_peer_count, received_at FROM heartbeats"
            " WHERE node_id = ? ORDER BY received_at DESC, id DESC LIMIT 1",
            (node_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="no heartbeat from this node")
    return StoredHeartbeat(**dict(row))
