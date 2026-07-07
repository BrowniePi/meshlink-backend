import json
import time
from contextlib import closing

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..db import connect

router = APIRouter(prefix="/heartbeat", tags=["heartbeat"])

# This is deliberately the ONLY node-to-internet channel in the system: a
# monitoring side-channel. Mesh message traffic never leaves the local network.


class PhoneReport(BaseModel):
    """Latest phone-ping answer for one phone (Phase 7).

    Produced by meshlink-node node/monitoring/phone_ping.py; every value the
    phone couldn't (or wasn't allowed to) report arrives as null.
    """

    peer_id: str = Field(min_length=1, max_length=128)
    lat: float | None = None
    lon: float | None = None
    battery: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    age_s: int = Field(default=0, ge=0)


class PhoneTelemetry(BaseModel):
    reports: list[PhoneReport] = []


class Heartbeat(BaseModel):
    node_id: str = Field(min_length=1, max_length=64)
    uptime_s: int = Field(ge=0)
    connected_phone_count: int = Field(ge=0)
    zone_id: int = Field(ge=0, le=0xFFFF)  # uint16, matches message format
    batman_peer_count: int = Field(ge=0)
    # Optional so pre-Phase-7 nodes keep beating unchanged.
    phone_telemetry: PhoneTelemetry | None = None


class StoredHeartbeat(Heartbeat):
    received_at: int


def _row_to_stored(row) -> StoredHeartbeat:
    data = dict(row)
    raw = data.pop("phone_telemetry", None)
    return StoredHeartbeat(
        **data,
        phone_telemetry=PhoneTelemetry(**json.loads(raw)) if raw else None,
    )


@router.post("", status_code=201, response_model=StoredHeartbeat)
def ingest(hb: Heartbeat) -> StoredHeartbeat:
    received_at = int(time.time())
    telemetry_json = (
        hb.phone_telemetry.model_dump_json() if hb.phone_telemetry else None
    )
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO heartbeats (node_id, uptime_s, connected_phone_count,"
            " zone_id, batman_peer_count, phone_telemetry, received_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (hb.node_id, hb.uptime_s, hb.connected_phone_count,
             hb.zone_id, hb.batman_peer_count, telemetry_json, received_at),
        )
    return StoredHeartbeat(**hb.model_dump(), received_at=received_at)


@router.get("/latest", response_model=list[StoredHeartbeat])
def latest_all() -> list[StoredHeartbeat]:
    """Most recent heartbeat per node — what the dashboard renders."""
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT h.node_id, h.uptime_s, h.connected_phone_count, h.zone_id,"
            " h.batman_peer_count, h.phone_telemetry, h.received_at"
            " FROM heartbeats h JOIN (SELECT node_id, MAX(id) AS max_id"
            " FROM heartbeats GROUP BY node_id) m ON h.id = m.max_id"
            " ORDER BY h.node_id",
        ).fetchall()
    return [_row_to_stored(row) for row in rows]


@router.get("/{node_id}/latest", response_model=StoredHeartbeat)
def latest(node_id: str) -> StoredHeartbeat:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT node_id, uptime_s, connected_phone_count, zone_id,"
            " batman_peer_count, phone_telemetry, received_at FROM heartbeats"
            " WHERE node_id = ? ORDER BY received_at DESC, id DESC LIMIT 1",
            (node_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="no heartbeat from this node")
    return _row_to_stored(row)
