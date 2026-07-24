"""Populate the backend with a realistic fleet so the NOC portal has something
to show: several zones, nodes in mixed health, plus a handful of issued tickets
and attestation tokens.

Posts v2 heartbeats (see heartbeat-payload.md) covering the interesting cases —
a battery-less mains node, a Mac dev node with null system metrics, a node
about to go stale. Run against a live backend:

    python scripts/seed_noc_demo.py [--base-url http://127.0.0.1:8000]
"""

import argparse
import json
import random
import secrets
import time
import urllib.request

EVENT_ID = "test-event-001"


def call(base: str, method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.load(resp) if resp.length != 0 else {}


def relay(received: int) -> dict:
    dropped = int(received * random.uniform(0.05, 0.15))
    accepted = received - dropped
    return {
        "received": received,
        "accepted": accepted,
        "dropped": dropped,
        "relayed_to_phones": accepted,
        "forwarded_cross_zone": int(accepted * 0.08),
        "broadcast_to_nodes": random.randint(2, 6),
        "attestations_cached": random.randint(4, 20),
    }


def pi_system() -> dict:
    return {
        "platform": "Linux-6.6.31-v8-aarch64-with-glibc2.36",
        "cpu_temp_c": round(random.uniform(44, 62), 1),
        "load_avg_1m": round(random.uniform(0.2, 1.4), 2),
        "mem_used_percent": round(random.uniform(30, 70), 1),
        "disk_used_percent": round(random.uniform(40, 75), 1),
    }


# (node_id, zone_id, zone_name, phones, batman_peers, battery, system, uptime_s)
FLEET = [
    ("meshlink-pi-01", 1, "Entrance", 8, 3,
     {"percent": 92, "charging": True, "source": "sysfs:BAT0"}, pi_system(), 51280),
    ("meshlink-pi-02", 1, "Entrance", 4, 3,
     {"percent": 61, "charging": False, "source": "sysfs:BAT0"}, pi_system(), 12040),
    ("meshlink-pi-03", 2, "Food Court", 11, 4,
     {"percent": 38, "charging": False, "source": "sysfs:BAT0"}, pi_system(), 8110),
    ("meshlink-pi-04", 3, "Main Stage", 17, 5,
     {"percent": 76, "charging": False, "source": "sysfs:BAT0"}, pi_system(), 4210),
    ("meshlink-pi-05", 3, "Main Stage", 14, 5,
     None, pi_system(), 60120),  # mains-powered, no battery
    ("meshlink-pi-06", 3, "Main Stage", 6, 4,
     {"percent": 19, "charging": False, "source": "sysfs:BAT0"}, pi_system(), 990),
    ("meshlink-mac-01", 4, "Ops Tent", 2, 2,
     None,  # Mac dev node: several system metrics unavailable
     {"platform": "macOS-14.5-arm64-arm-64bit", "cpu_temp_c": None,
      "load_avg_1m": 1.1, "mem_used_percent": None, "disk_used_percent": 55.0},
     72300),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--tickets", type=int, default=5)
    args = parser.parse_args()
    base = args.base_url

    now = int(time.time())
    for node_id, zid, zname, phones, peers, battery, system, uptime in FLEET:
        ble = phones * 3 // 5
        wifi = phones - ble
        # Node clock only. Liveness is computed from the backend's receive
        # time (Pi clocks drift), so a backdated sent_at does NOT make a node
        # render stale — every seeded node shows online until it stops beating.
        sent = now - random.randint(2, 25)
        hb = {
            "heartbeat_version": 2,
            "node_id": node_id,
            "zone_id": zid,
            "zone_name": zname,
            "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(sent)),
            "uptime_s": uptime,
            "connected_phone_count": phones,
            "batman_peer_count": peers,
            "phones": {
                "ble_count": ble,
                "wifi_count": wifi,
                "peers": [secrets.token_hex(6) for _ in range(ble)]
                + [f"wifi:10.78.0.{random.randint(2, 250)}:{random.randint(1024, 65535)}"
                   for _ in range(wifi)],
            },
            "battery": battery,
            "relay": relay(random.randint(60, 400)),
            "system": system,
        }
        call(base, "POST", "/heartbeat", hb)
        print(f"heartbeat  : {node_id:16} zone {zid} ({zname})")

    for _ in range(args.tickets):
        pk = secrets.token_hex(32)
        ticket = call(base, "POST", "/functions/v1/tickets",
                      {"event_id": EVENT_ID, "buyer_pubkey": pk})
        call(base, "POST", "/functions/v1/attestation-token",
             {"ticket_id": ticket["ticket_id"], "event_id": EVENT_ID,
              "device_pubkey": pk})
        print(f"issued     : ticket {ticket['ticket_id'][:12]}… + attestation token")

    print("\nSeed complete. Open the portal at "
          f"{base}/noc?token=$VENUE_NOC_TOKEN")


if __name__ == "__main__":
    main()
