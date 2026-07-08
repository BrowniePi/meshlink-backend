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


class Phones(BaseModel):
    ble_count: int = 0
    wifi_count: int = 0
    peers: list[str] = []


class Battery(BaseModel):
    percent: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    source: str | None = None


class Relay(BaseModel):
    received: int | None = None
    accepted: int | None = None
    dropped: int | None = None
    relayed_to_phones: int | None = None
    forwarded_cross_zone: int | None = None
    broadcast_to_nodes: int | None = None
    attestations_cached: int | None = None


class System(BaseModel):
    platform: str | None = None
    cpu_temp_c: float | None = None
    load_avg_1m: float | None = None
    mem_used_percent: float | None = None
    disk_used_percent: float | None = None


class Heartbeat(BaseModel):
    heartbeat_version: int = 1
    node_id: str = Field(min_length=1, max_length=64)
    uptime_s: int = Field(ge=0)
    connected_phone_count: int = Field(ge=0)
    zone_id: int = Field(ge=0, le=0xFFFF)  # uint16, matches message format
    batman_peer_count: int = Field(ge=0)
    # All below optional so pre-Phase-7 nodes keep beating unchanged.
    zone_name: str | None = None
    sent_at: str | None = None
    phones: Phones | None = None
    battery: Battery | None = None
    relay: Relay | None = None
    system: System | None = None
    phone_telemetry: PhoneTelemetry | None = None


class StoredHeartbeat(Heartbeat):
    received_at: int


def _row_to_stored(row) -> StoredHeartbeat:
    data = dict(row)
    telemetry_raw = data.pop("phone_telemetry", None)
    relay_raw = data.pop("relay_json", None)
    ble_count = data.pop("ble_count", None)
    wifi_count = data.pop("wifi_count", None)
    battery_percent = data.pop("battery_percent", None)
    battery_charging = data.pop("battery_charging", None)
    battery_source = data.pop("battery_source", None)
    platform = data.pop("platform", None)
    cpu_temp_c = data.pop("cpu_temp_c", None)
    load_avg_1m = data.pop("load_avg_1m", None)
    mem_used_percent = data.pop("mem_used_percent", None)
    disk_used_percent = data.pop("disk_used_percent", None)

    battery = None
    if battery_percent is not None or battery_charging is not None or battery_source is not None:
        battery = Battery(
            percent=battery_percent,
            charging=None if battery_charging is None else bool(battery_charging),
            source=battery_source,
        )
    system = None
    if any(v is not None for v in (platform, cpu_temp_c, load_avg_1m, mem_used_percent, disk_used_percent)):
        system = System(
            platform=platform, cpu_temp_c=cpu_temp_c, load_avg_1m=load_avg_1m,
            mem_used_percent=mem_used_percent, disk_used_percent=disk_used_percent,
        )
    phones = None
    if ble_count is not None or wifi_count is not None:
        phones = Phones(ble_count=ble_count or 0, wifi_count=wifi_count or 0)

    return StoredHeartbeat(
        **data,
        phone_telemetry=PhoneTelemetry(**json.loads(telemetry_raw)) if telemetry_raw else None,
        relay=Relay(**json.loads(relay_raw)) if relay_raw else None,
        battery=battery,
        system=system,
        phones=phones,
    )


@router.post("", status_code=201, response_model=StoredHeartbeat)
def ingest(hb: Heartbeat) -> StoredHeartbeat:
    received_at = int(time.time())
    telemetry_json = (
        hb.phone_telemetry.model_dump_json() if hb.phone_telemetry else None
    )
    relay_json = hb.relay.model_dump_json() if hb.relay else None
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO heartbeats (node_id, uptime_s, connected_phone_count,"
            " zone_id, batman_peer_count, phone_telemetry, received_at,"
            " zone_name, sent_at, ble_count, wifi_count, battery_percent,"
            " battery_charging, battery_source, relay_json, platform,"
            " cpu_temp_c, load_avg_1m, mem_used_percent, disk_used_percent)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                hb.node_id, hb.uptime_s, hb.connected_phone_count,
                hb.zone_id, hb.batman_peer_count, telemetry_json, received_at,
                hb.zone_name, hb.sent_at,
                hb.phones.ble_count if hb.phones else None,
                hb.phones.wifi_count if hb.phones else None,
                hb.battery.percent if hb.battery else None,
                None if not hb.battery or hb.battery.charging is None
                else int(hb.battery.charging),
                hb.battery.source if hb.battery else None,
                relay_json,
                hb.system.platform if hb.system else None,
                hb.system.cpu_temp_c if hb.system else None,
                hb.system.load_avg_1m if hb.system else None,
                hb.system.mem_used_percent if hb.system else None,
                hb.system.disk_used_percent if hb.system else None,
            ),
        )
    return StoredHeartbeat(**hb.model_dump(), received_at=received_at)


_SELECT_COLUMNS = (
    "h.node_id, h.uptime_s, h.connected_phone_count, h.zone_id,"
    " h.batman_peer_count, h.phone_telemetry, h.received_at, h.zone_name,"
    " h.sent_at, h.ble_count, h.wifi_count, h.battery_percent,"
    " h.battery_charging, h.battery_source, h.relay_json, h.platform,"
    " h.cpu_temp_c, h.load_avg_1m, h.mem_used_percent, h.disk_used_percent"
)


@router.get("/latest", response_model=list[StoredHeartbeat])
def latest_all() -> list[StoredHeartbeat]:
    """Most recent heartbeat per node — what the dashboard renders."""
    with closing(connect()) as conn:
        rows = conn.execute(
            f"SELECT {_SELECT_COLUMNS}"
            " FROM heartbeats h JOIN (SELECT node_id, MAX(id) AS max_id"
            " FROM heartbeats GROUP BY node_id) m ON h.id = m.max_id"
            " ORDER BY h.node_id",
        ).fetchall()
    return [_row_to_stored(row) for row in rows]


@router.get("/{node_id}/latest", response_model=StoredHeartbeat)
def latest(node_id: str) -> StoredHeartbeat:
    with closing(connect()) as conn:
        row = conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM heartbeats h"
            " WHERE h.node_id = ? ORDER BY h.received_at DESC, h.id DESC LIMIT 1",
            (node_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="no heartbeat from this node")
    return _row_to_stored(row)
