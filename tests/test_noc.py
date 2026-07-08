V2_HB = {
    "heartbeat_version": 2,
    "node_id": "meshlink-pi-01",
    "zone_id": 3,
    "zone_name": "Main Stage",
    "sent_at": "2026-07-07T18:30:12+00:00",
    "uptime_s": 4210,
    "connected_phone_count": 5,
    "batman_peer_count": 2,
    "phones": {"ble_count": 3, "wifi_count": 2, "peers": ["AA:BB:CC:DD:EE:FF"]},
    "battery": {"percent": 76, "charging": False, "source": "sysfs:BAT0"},
    "relay": {"received": 132, "accepted": 118, "dropped": 14},
    "system": {"platform": "Linux", "cpu_temp_c": 51.2, "load_avg_1m": 0.42,
               "mem_used_percent": 38.5, "disk_used_percent": 61.0},
}


def test_v2_payload_round_trips_through_latest(client):
    assert client.post("/heartbeat", json=V2_HB).status_code == 201
    latest = client.get("/heartbeat/meshlink-pi-01/latest").json()
    assert latest["battery"]["percent"] == 76
    assert latest["relay"]["dropped"] == 14
    assert latest["system"]["cpu_temp_c"] == 51.2
    assert latest["zone_name"] == "Main Stage"


def test_overview_groups_nodes_by_zone(client):
    client.post("/heartbeat", json=V2_HB)
    client.post("/heartbeat", json={**V2_HB, "node_id": "meshlink-pi-02"})
    client.post("/heartbeat", json={**V2_HB, "node_id": "meshlink-mac-01",
                                    "zone_id": 4, "zone_name": "Ops Tent"})
    ov = client.get("/api/overview").json()
    assert ov["totals"]["zones"] == 2
    assert ov["totals"]["nodes"] == 3
    zone3 = next(z for z in ov["zones"] if z["zone_id"] == 3)
    assert zone3["node_count"] == 2
    assert {n["node_id"] for n in zone3["nodes"]} == {"meshlink-pi-01", "meshlink-pi-02"}


def test_overview_missing_battery_is_null_not_zero(client):
    hb = {k: v for k, v in V2_HB.items() if k != "battery"}
    client.post("/heartbeat", json=hb)
    node = client.get("/api/overview").json()["zones"][0]["nodes"][0]
    assert node["battery"] is None


def test_db_views_expose_issued_records(client):
    ticket = client.post(
        "/tickets", json={"event_id": "e", "buyer_pubkey": "ab" * 32}
    ).json()
    client.post("/attestation/token", json={
        "ticket_id": ticket["ticket_id"], "event_id": "e",
        "device_pubkey": "ab" * 32})

    tickets = client.get("/api/db/tickets").json()
    assert tickets["count"] == 1
    assert tickets["rows"][0]["event_id"] == "e"

    attns = client.get("/api/db/attestations").json()
    assert attns["count"] == 1
    assert attns["rows"][0]["device_pubkey"] == "ab" * 32
    assert attns["rows"][0]["token_bytes"] > 0
