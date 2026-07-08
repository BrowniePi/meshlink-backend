"""Phase 7: phone_telemetry ingestion/round-trip and the dashboard page."""

HB = {
    "node_id": "node-1",
    "uptime_s": 3600,
    "connected_phone_count": 2,
    "zone_id": 3,
    "batman_peer_count": 1,
}

TELEMETRY = {
    "reports": [
        {"peer_id": "phoneA", "lat": 51.5074, "lon": -0.1278,
         "battery": 84, "charging": True, "age_s": 12},
        {"peer_id": "phoneB", "lat": None, "lon": None,
         "battery": 9, "charging": None, "age_s": 130},
    ]
}


def test_heartbeat_round_trips_phone_telemetry(client):
    resp = client.post("/heartbeat", json={**HB, "phone_telemetry": TELEMETRY})
    assert resp.status_code == 201
    assert resp.json()["phone_telemetry"] == TELEMETRY

    latest = client.get("/heartbeat/node-1/latest")
    assert latest.status_code == 200
    assert latest.json()["phone_telemetry"] == TELEMETRY


def test_heartbeat_without_telemetry_still_accepted(client):
    resp = client.post("/heartbeat", json=HB)  # pre-Phase-7 node
    assert resp.status_code == 201
    assert client.get("/heartbeat/node-1/latest").json()["phone_telemetry"] is None


def test_latest_all_returns_one_entry_per_node(client):
    client.post("/heartbeat", json=HB)
    client.post("/heartbeat", json={**HB, "uptime_s": 3660,
                                    "phone_telemetry": TELEMETRY})
    client.post("/heartbeat", json={**HB, "node_id": "node-2", "zone_id": 7})

    entries = client.get("/heartbeat/latest").json()
    assert [e["node_id"] for e in entries] == ["node-1", "node-2"]
    assert entries[0]["uptime_s"] == 3660  # the newer beat won
    assert entries[0]["phone_telemetry"] == TELEMETRY
    assert entries[1]["phone_telemetry"] is None


def test_telemetry_rejects_out_of_range_battery(client):
    bad = {"reports": [{"peer_id": "phoneA", "battery": 101}]}
    resp = client.post("/heartbeat", json={**HB, "phone_telemetry": bad})
    assert resp.status_code == 422


def test_dashboard_renders_nodes_and_reports(client):
    client.post("/heartbeat", json={**HB, "phone_telemetry": TELEMETRY})
    client.post("/heartbeat", json={**HB, "node_id": "node-2", "zone_id": 7})

    page = client.get("/dashboard")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    body = page.text
    assert "node-1" in body and "node-2" in body
    assert "51.50740, -0.12780" in body  # phoneA's location
    assert "84%" in body
    assert "not shared" in body  # phoneB declined location
    assert "No phone telemetry reported yet." in body  # node-2's empty state


def test_dashboard_empty_state(client):
    page = client.get("/dashboard")
    assert page.status_code == 200
    assert "No heartbeats received yet." in page.text


def test_dashboard_escapes_untrusted_ids(client):
    client.post("/heartbeat", json={
        **HB,
        "node_id": "<script>alert(1)</script>",
        "phone_telemetry": {"reports": [{"peer_id": "<img src=x>"}]},
    })
    body = client.get("/dashboard").text
    assert "<script>" not in body
    assert "<img" not in body
