import json
import time
from contextlib import closing

from fastapi import APIRouter

from ..db import connect

router = APIRouter(prefix="/api", tags=["noc"])

# A node is considered offline after ~3 missed 60 s intervals (see
# heartbeat-payload.md "Backend expectations"). Between one missed beat and the
# offline threshold we surface a "stale" warning tier so the portal can show a
# node going quiet before it is fully written off.
STALE_AFTER_S = 90
OFFLINE_AFTER_S = 180


def _status(seconds_since: int) -> str:
    if seconds_since <= STALE_AFTER_S:
        return "online"
    if seconds_since <= OFFLINE_AFTER_S:
        return "stale"
    return "offline"


def _latest_per_node(conn) -> list:
    # One row per node: its most recent heartbeat. Correlated subquery keeps it
    # simple and is fine at NOC scale (tens of nodes, not millions of rows).
    return conn.execute(
        "SELECT h.* FROM heartbeats h"
        " JOIN (SELECT node_id, MAX(received_at) AS mx, MAX(id) AS mid"
        "       FROM heartbeats GROUP BY node_id) latest"
        " ON h.node_id = latest.node_id AND h.received_at = latest.mx"
        "    AND h.id = latest.mid"
        " ORDER BY h.zone_id, h.node_id"
    ).fetchall()


def _node_view(row, now: int) -> dict:
    seconds_since = now - row["received_at"]
    relay = json.loads(row["relay_json"]) if row["relay_json"] else None
    phone_telemetry = (
        json.loads(row["phone_telemetry"]) if row["phone_telemetry"] else None
    )
    battery = None
    if row["battery_percent"] is not None or row["battery_source"] is not None:
        battery = {
            "percent": row["battery_percent"],
            "charging": None if row["battery_charging"] is None
            else bool(row["battery_charging"]),
            "source": row["battery_source"],
        }
    return {
        "node_id": row["node_id"],
        "zone_id": row["zone_id"],
        "zone_name": row["zone_name"] or f"Zone {row['zone_id']}",
        "status": _status(seconds_since),
        "seconds_since_beat": seconds_since,
        "received_at": row["received_at"],
        "sent_at": row["sent_at"],
        "uptime_s": row["uptime_s"],
        "connected_phone_count": row["connected_phone_count"],
        "ble_count": row["ble_count"],
        "wifi_count": row["wifi_count"],
        "batman_peer_count": row["batman_peer_count"],
        "battery": battery,
        "relay": relay,
        "phone_telemetry": phone_telemetry,
        "system": {
            "platform": row["platform"],
            "cpu_temp_c": row["cpu_temp_c"],
            "load_avg_1m": row["load_avg_1m"],
            "mem_used_percent": row["mem_used_percent"],
            "disk_used_percent": row["disk_used_percent"],
        },
    }


@router.get("/overview")
def overview() -> dict:
    """Everything the NOC dashboard needs in one call: nodes grouped by zone,
    fleet totals, and a snapshot timestamp."""
    now = int(time.time())
    with closing(connect()) as conn:
        rows = _latest_per_node(conn)
        ticket_count = conn.execute("SELECT COUNT(*) c FROM tickets").fetchone()["c"]
        attn_count = conn.execute("SELECT COUNT(*) c FROM attestations").fetchone()["c"]

    nodes = [_node_view(r, now) for r in rows]

    zones: dict[int, dict] = {}
    for node in nodes:
        z = zones.setdefault(node["zone_id"], {
            "zone_id": node["zone_id"],
            "zone_name": node["zone_name"],
            "nodes": [],
        })
        z["nodes"].append(node)

    zone_list = sorted(zones.values(), key=lambda z: z["zone_id"])
    for z in zone_list:
        statuses = [n["status"] for n in z["nodes"]]
        z["online_count"] = statuses.count("online")
        z["node_count"] = len(z["nodes"])
        z["phone_count"] = sum(n["connected_phone_count"] for n in z["nodes"])
        # Worst node status bubbles up to the zone header.
        z["status"] = ("offline" if "offline" in statuses
                       else "stale" if "stale" in statuses else "online")

    return {
        "generated_at": now,
        "totals": {
            "zones": len(zone_list),
            "nodes": len(nodes),
            "nodes_online": sum(1 for n in nodes if n["status"] == "online"),
            "phones": sum(n["connected_phone_count"] for n in nodes),
            "tickets_issued": ticket_count,
            "attestations_issued": attn_count,
        },
        "zones": zone_list,
    }


@router.get("/db/tickets")
def db_tickets() -> dict:
    """Raw ticket audit log for the 'View database' panel."""
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT ticket_id, event_id, buyer_pubkey, issued_at, expires_at"
            " FROM tickets ORDER BY issued_at DESC"
        ).fetchall()
    return {"rows": [dict(r) for r in rows], "count": len(rows)}


@router.get("/db/attestations")
def db_attestations() -> dict:
    """Raw attestation audit log for the 'View database' panel."""
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT id, ticket_id, event_id, device_pubkey, token, token_bytes,"
            " issued_at, expires_at FROM attestations ORDER BY issued_at DESC"
        ).fetchall()
    return {"rows": [dict(r) for r in rows], "count": len(rows)}
