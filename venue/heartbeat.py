"""Node heartbeat contract (v2) and the NOC's view of it.

Nodes POST the flat body documented in heartbeat-payload.md once per interval.
It is the only node->internet traffic in the system: counters and status only,
never message content or keys.

Storage is deliberately the cloud shape — the whole validated body as one JSON
payload — so the local mirror and the Supabase heartbeats table hold identical
rows and the outbox replay is a straight forward.
"""
import json

from pydantic import BaseModel, ConfigDict, Field

# A node beats every 60 s. One missed beat is noise; three means it is gone
# (heartbeat-payload.md "Backend expectations"). Between those we surface a
# "stale" tier so the portal shows a node going quiet before writing it off.
STALE_AFTER_S = 90
OFFLINE_AFTER_S = 180


class _Lenient(BaseModel):
    # The node side grows fields within v2 without notice; only shape-breaking
    # changes bump the version. Ignoring unknowns keeps old backends working
    # against newer nodes.
    model_config = ConfigDict(extra="ignore")


class PhoneReport(_Lenient):
    """Latest phone-ping answer for one phone. Every value the phone couldn't
    (or wasn't allowed to) report arrives as null."""

    peer_id: str = Field(min_length=1, max_length=128)
    lat: float | None = None
    lon: float | None = None
    battery: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    age_s: int = Field(default=0, ge=0)


class PhoneTelemetry(_Lenient):
    reports: list[PhoneReport] = []


class Phones(_Lenient):
    ble_count: int = 0
    wifi_count: int = 0
    peers: list[str] = []


class Battery(_Lenient):
    percent: int | None = Field(default=None, ge=0, le=100)
    charging: bool | None = None
    source: str | None = None


class Relay(_Lenient):
    received: int | None = None
    accepted: int | None = None
    dropped: int | None = None
    relayed_to_phones: int | None = None
    forwarded_cross_zone: int | None = None
    broadcast_to_nodes: int | None = None
    attestations_cached: int | None = None


class System(_Lenient):
    platform: str | None = None
    cpu_temp_c: float | None = None
    load_avg_1m: float | None = None
    mem_used_percent: float | None = None
    disk_used_percent: float | None = None


class Heartbeat(_Lenient):
    heartbeat_version: int = 1
    node_id: str = Field(min_length=1, max_length=64)
    uptime_s: int = Field(ge=0)
    connected_phone_count: int = Field(ge=0)
    zone_id: int = Field(ge=0, le=0xFFFF)  # uint16, matches message format
    batman_peer_count: int = Field(ge=0)
    # All below optional so pre-v2 nodes keep beating unchanged.
    zone_name: str | None = None
    sent_at: str | None = None
    phones: Phones | None = None
    battery: Battery | None = None
    relay: Relay | None = None
    system: System | None = None
    phone_telemetry: PhoneTelemetry | None = None


def status_for(seconds_since: int) -> str:
    if seconds_since <= STALE_AFTER_S:
        return "online"
    if seconds_since <= OFFLINE_AFTER_S:
        return "stale"
    return "offline"


def node_view(node_id: str, payload: str | dict, received_at: int,
              now: int) -> dict:
    """One stored heartbeat -> the node object the portal renders.

    Tolerates a payload that fails validation (a node mid-upgrade, a hand-
    written row): the node still appears with its liveness, just without
    telemetry. A NOC that hides a node because its JSON changed is worse than
    one that shows it plainly.
    """
    raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
    seconds_since = max(0, now - received_at)
    try:
        hb = Heartbeat.model_validate({**raw, "node_id": node_id})
    except ValueError:
        zone_id = raw.get("zone_id") if isinstance(raw.get("zone_id"), int) else 0
        return {
            "node_id": node_id, "zone_id": zone_id,
            "zone_name": raw.get("zone_name") or f"Zone {zone_id}",
            "status": status_for(seconds_since),
            "seconds_since_beat": seconds_since, "received_at": received_at,
            "sent_at": None, "uptime_s": None, "connected_phone_count": 0,
            "ble_count": None, "wifi_count": None, "batman_peer_count": None,
            "battery": None, "relay": None, "phone_telemetry": None,
            "system": {}, "malformed": True,
        }
    return {
        "node_id": hb.node_id,
        "zone_id": hb.zone_id,
        "zone_name": hb.zone_name or f"Zone {hb.zone_id}",
        "status": status_for(seconds_since),
        "seconds_since_beat": seconds_since,
        "received_at": received_at,
        "sent_at": hb.sent_at,
        "uptime_s": hb.uptime_s,
        "connected_phone_count": hb.connected_phone_count,
        "ble_count": hb.phones.ble_count if hb.phones else None,
        "wifi_count": hb.phones.wifi_count if hb.phones else None,
        "batman_peer_count": hb.batman_peer_count,
        # null battery means mains-powered, which the portal renders as MAINS —
        # it must stay null rather than becoming a zero-percent battery.
        "battery": hb.battery.model_dump() if hb.battery else None,
        "relay": hb.relay.model_dump() if hb.relay else None,
        "phone_telemetry": (hb.phone_telemetry.model_dump()
                            if hb.phone_telemetry else None),
        "system": hb.system.model_dump() if hb.system else {},
    }


def group_into_zones(nodes: list[dict]) -> list[dict]:
    zones: dict[int, dict] = {}
    for node in nodes:
        zone = zones.setdefault(node["zone_id"], {
            "zone_id": node["zone_id"],
            "zone_name": node["zone_name"],
            "nodes": [],
        })
        zone["nodes"].append(node)

    zone_list = sorted(zones.values(), key=lambda z: z["zone_id"])
    for zone in zone_list:
        statuses = [n["status"] for n in zone["nodes"]]
        zone["online_count"] = statuses.count("online")
        zone["node_count"] = len(zone["nodes"])
        zone["phone_count"] = sum(n["connected_phone_count"]
                                  for n in zone["nodes"])
        # Worst node status bubbles up to the zone header.
        zone["status"] = ("offline" if "offline" in statuses
                          else "stale" if "stale" in statuses else "online")
    return zone_list
