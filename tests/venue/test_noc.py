import json
import time

import pytest
from fastapi.testclient import TestClient

from venue import domain, heartbeat
from venue import main as venue_main
from venue.sync import SyncWorker

TOKEN = {"Authorization": "Bearer noc-test-token"}


def beat(node_id: str, zone_id: int = 1, **overrides) -> dict:
    body = {
        "heartbeat_version": 2,
        "node_id": node_id,
        "zone_id": zone_id,
        "zone_name": f"Zone {zone_id}",
        "uptime_s": 4210,
        "connected_phone_count": 5,
        "batman_peer_count": 2,
        "phones": {"ble_count": 3, "wifi_count": 2, "peers": ["aa:bb"]},
        "battery": {"percent": 76, "charging": False, "source": "sysfs:BAT0"},
        "relay": {"received": 100, "accepted": 90, "dropped": 10},
        "system": {"platform": "Linux", "cpu_temp_c": 51.2},
    }
    body.update(overrides)
    return body


@pytest.fixture
def client(venue_env, monkeypatch):
    monkeypatch.setattr(SyncWorker, "start", lambda self: None)
    with TestClient(venue_main.app) as test_client:
        yield test_client


def _age_beat(db, node_id: str, seconds: int) -> None:
    """Backdate a stored beat — liveness comes from receive time, not sent_at."""
    db.execute("UPDATE heartbeats SET received_at = ? WHERE node_id = ?",
               (int(time.time()) - seconds, node_id))
    db.commit()


# --- auth ---------------------------------------------------------------------

def test_portal_without_token_serves_login_not_data(client):
    resp = client.get("/noc")
    assert resp.status_code == 401
    assert "Operator token" in resp.text


def test_portal_with_query_token_sets_cookie(client):
    resp = client.get("/noc?token=noc-test-token")
    assert resp.status_code == 200
    assert "MeshLink" in resp.text
    assert resp.cookies.get("noc_token") == "noc-test-token"


def test_api_rejects_wrong_token(client):
    resp = client.get("/api/overview",
                      headers={"Authorization": "Bearer wrong"})
    assert resp.status_code == 401


def test_audit_log_requires_token(client):
    assert client.get("/api/db/tickets").status_code == 401
    assert client.post("/admin/sync-from-master").status_code == 401


def test_noc_disabled_when_token_unset(client, monkeypatch):
    from venue import config
    monkeypatch.setenv("VENUE_NOC_TOKEN", "")
    config.get_settings.cache_clear()
    resp = client.get("/api/overview", headers=TOKEN)
    assert resp.status_code == 503
    config.get_settings.cache_clear()


# --- heartbeat ingest ----------------------------------------------------------

def test_flat_v2_heartbeat_is_accepted_and_stored(client):
    resp = client.post("/heartbeat", json=beat("pi-01"))
    assert resp.status_code == 201
    assert resp.json()["received_at"] > 0

    rows = domain.latest_heartbeats(client.app.state.db)
    assert len(rows) == 1
    assert rows[0][0] == "pi-01"
    assert json.loads(rows[0][1])["zone_name"] == "Zone 1"


def test_heartbeat_is_queued_for_the_cloud(client):
    client.post("/heartbeat", json=beat("pi-01"))
    ops = client.app.state.db.execute(
        "SELECT op FROM outbox").fetchall()
    assert ("heartbeat",) in ops


def test_unknown_fields_are_ignored_not_rejected(client):
    # Nodes grow v2 fields without notice; an old backend must keep accepting.
    resp = client.post("/heartbeat",
                       json=beat("pi-01", future_field={"x": 1}))
    assert resp.status_code == 201


def test_malformed_heartbeat_is_rejected(client):
    resp = client.post("/heartbeat", json={"node_id": "pi-01"})
    assert resp.status_code == 422


def test_cloud_shaped_ingest_still_works(client):
    resp = client.post("/rest/v1/heartbeats",
                       json={"node_id": "pi-09", "payload": beat("pi-09")})
    assert resp.status_code == 201
    assert domain.latest_heartbeats(client.app.state.db)[0][0] == "pi-09"


def test_only_latest_beat_per_node_is_reported(client):
    client.post("/heartbeat", json=beat("pi-01", uptime_s=100))
    client.post("/heartbeat", json=beat("pi-01", uptime_s=200))
    rows = domain.latest_heartbeats(client.app.state.db)
    assert len(rows) == 1
    assert json.loads(rows[0][1])["uptime_s"] == 200


def test_retention_bounds_stored_beats_per_node(db):
    for i in range(10):
        domain.record_heartbeat(db, "pi-01", beat("pi-01", uptime_s=i),
                                retain_per_node=3)
    count = db.execute(
        "SELECT COUNT(*) FROM heartbeats WHERE node_id = 'pi-01'").fetchone()[0]
    assert count == 3
    # The newest must survive the prune.
    assert json.loads(domain.latest_heartbeats(db)[0][1])["uptime_s"] == 9


# --- overview -----------------------------------------------------------------

def test_overview_groups_nodes_into_zones(client):
    client.post("/heartbeat", json=beat("pi-01", zone_id=1))
    client.post("/heartbeat", json=beat("pi-02", zone_id=1))
    client.post("/heartbeat", json=beat("pi-03", zone_id=2))

    body = client.get("/api/overview", headers=TOKEN).json()
    assert body["totals"] == {
        "zones": 2, "nodes": 3, "nodes_online": 3, "phones": 15,
        "tickets_issued": 0, "attestations_issued": 0,
    }
    zone1 = body["zones"][0]
    assert zone1["zone_id"] == 1
    assert zone1["node_count"] == 2
    assert zone1["online_count"] == 2
    assert zone1["phone_count"] == 10


def test_status_tiers_track_time_since_last_beat(client):
    for node, age in (("fresh", 5), ("quiet", 120), ("gone", 600)):
        client.post("/heartbeat", json=beat(node))
        _age_beat(client.app.state.db, node, age)

    nodes = {n["node_id"]: n
             for z in client.get("/api/overview", headers=TOKEN).json()["zones"]
             for n in z["nodes"]}
    assert nodes["fresh"]["status"] == "online"
    assert nodes["quiet"]["status"] == "stale"
    assert nodes["gone"]["status"] == "offline"


def test_zone_status_takes_the_worst_node(client):
    client.post("/heartbeat", json=beat("ok", zone_id=7))
    client.post("/heartbeat", json=beat("dead", zone_id=7))
    _age_beat(client.app.state.db, "dead", 600)

    zone = client.get("/api/overview", headers=TOKEN).json()["zones"][0]
    assert zone["status"] == "offline"
    assert zone["online_count"] == 1
    assert zone["node_count"] == 2


def test_absent_battery_stays_null_not_zero(client):
    # payload rule: null battery means mains-powered, never a flat battery.
    client.post("/heartbeat", json=beat("mains", battery=None))
    node = client.get("/api/overview", headers=TOKEN).json()["zones"][0]["nodes"][0]
    assert node["battery"] is None


def test_malformed_stored_payload_still_shows_the_node(client):
    db = client.app.state.db
    db.execute("INSERT INTO heartbeats (node_id, payload, received_at)"
               " VALUES (?, ?, ?)",
               ("weird", json.dumps({"zone_id": 4, "junk": True}),
                int(time.time())))
    db.commit()
    node = client.get("/api/overview", headers=TOKEN).json()["zones"][0]["nodes"][0]
    assert node["node_id"] == "weird"
    assert node["status"] == "online"
    assert node["malformed"] is True


def test_overview_is_not_proxied_when_the_uplink_is_up(client):
    # The pass-through middleware forwards everything upstream when online;
    # the NOC must stay local or it would 404 against Supabase.
    client.post("/heartbeat", json=beat("pi-01"))
    client.app.state.worker.online = True
    try:
        body = client.get("/api/overview", headers=TOKEN).json()
        assert body["totals"]["nodes"] == 1
        assert body["mode"] == "online"
    finally:
        client.app.state.worker.online = False


def test_heartbeat_ingest_is_not_proxied_when_online(client):
    client.app.state.worker.online = True
    try:
        assert client.post("/heartbeat", json=beat("pi-01")).status_code == 201
        assert len(domain.latest_heartbeats(client.app.state.db)) == 1
    finally:
        client.app.state.worker.online = False


# --- audit log ------------------------------------------------------------------

def test_audit_log_lists_tickets_and_attestations(client):
    ticket = client.post("/functions/v1/tickets", json={
        "event_id": "evt-1", "buyer_pubkey": "cc" * 32}).json()
    resp = client.post("/functions/v1/attestation-token", json={
        "ticket_id": ticket["ticket_id"], "event_id": "evt-1",
        "device_pubkey": "cc" * 32})
    assert resp.status_code == 200

    tickets = client.get("/api/db/tickets", headers=TOKEN).json()
    assert tickets["count"] == 1
    assert tickets["rows"][0]["event_id"] == "evt-1"

    attns = client.get("/api/db/attestations", headers=TOKEN).json()
    assert attns["count"] == 1
    assert attns["rows"][0]["ticket_id"] == ticket["ticket_id"]
    assert attns["rows"][0]["token_bytes"] > 0

    totals = client.get("/api/overview", headers=TOKEN).json()["totals"]
    assert totals["tickets_issued"] == 1
    assert totals["attestations_issued"] == 1


def test_issued_attestation_is_queued_for_the_cloud(client):
    ticket = client.post("/functions/v1/tickets", json={
        "event_id": "evt-1", "buyer_pubkey": "cc" * 32}).json()
    client.post("/functions/v1/attestation-token", json={
        "ticket_id": ticket["ticket_id"], "event_id": "evt-1",
        "device_pubkey": "cc" * 32})
    ops = [r[0] for r in client.app.state.db.execute(
        "SELECT op FROM outbox").fetchall()]
    assert "attestation" in ops


def test_unknown_audit_table_is_rejected(client):
    assert client.get("/api/db/profiles", headers=TOKEN).status_code == 404


# --- status helper --------------------------------------------------------------

@pytest.mark.parametrize("seconds,expected", [
    (0, "online"), (90, "online"), (91, "stale"),
    (180, "stale"), (181, "offline"),
])
def test_status_thresholds(seconds, expected):
    assert heartbeat.status_for(seconds) == expected
