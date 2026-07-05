HB = {
    "node_id": "node-1",
    "uptime_s": 3600,
    "connected_phone_count": 12,
    "zone_id": 3,
    "batman_peer_count": 2,
}


def test_ingest_and_query_latest(client):
    resp = client.post("/heartbeat", json=HB)
    assert resp.status_code == 201
    assert resp.json()["received_at"] > 0

    latest = client.get("/heartbeat/node-1/latest")
    assert latest.status_code == 200
    assert latest.json()["connected_phone_count"] == 12


def test_latest_returns_most_recent(client):
    client.post("/heartbeat", json=HB)
    client.post("/heartbeat", json={**HB, "uptime_s": 3660, "connected_phone_count": 15})
    latest = client.get("/heartbeat/node-1/latest").json()
    assert latest["uptime_s"] == 3660
    assert latest["connected_phone_count"] == 15


def test_latest_scoped_per_node(client):
    client.post("/heartbeat", json=HB)
    client.post("/heartbeat", json={**HB, "node_id": "node-2", "zone_id": 7})
    assert client.get("/heartbeat/node-1/latest").json()["zone_id"] == 3
    assert client.get("/heartbeat/node-2/latest").json()["zone_id"] == 7


def test_unknown_node_404(client):
    assert client.get("/heartbeat/ghost/latest").status_code == 404


def test_rejects_invalid_zone(client):
    resp = client.post("/heartbeat", json={**HB, "zone_id": 0x10000})
    assert resp.status_code == 422
