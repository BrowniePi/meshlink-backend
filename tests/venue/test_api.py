import time

import jwt
import pytest
from fastapi.testclient import TestClient

from venue import main as venue_main
from venue.sync import SyncWorker

from helpers import seed_user


def _bearer(username: str) -> dict:
    token = jwt.encode(
        {"sub": f"uuid-{username}", "aud": "authenticated",
         "exp": int(time.time()) + 300,
         "user_metadata": {"username": username}},
        "test-hs256-secret", algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(venue_env, monkeypatch):
    # Keep the sync thread out of tests; worker.online stays False (offline).
    monkeypatch.setattr(SyncWorker, "start", lambda self: None)
    with TestClient(venue_main.app) as test_client:
        seed_user(venue_main.app.state.db, "alice")
        seed_user(venue_main.app.state.db, "bob")
        yield test_client


def test_health_reports_offline_mode(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["mode"] == "offline"


def test_offline_friend_and_message_flow(client):
    alice, bob = _bearer("alice"), _bearer("bob")

    resp = client.post("/rest/v1/rpc/send_friend_request",
                       json={"to_username": "bob"}, headers=alice)
    assert resp.status_code == 200

    resp = client.post("/rest/v1/rpc/get_friend_requests", json={},
                       headers=bob)
    assert resp.json()["incoming"][0]["from_user"] == "alice"

    resp = client.post("/rest/v1/rpc/accept_friend_request",
                       json={"from_username": "alice"}, headers=bob)
    assert resp.json()["friend"]["username"] == "alice"

    resp = client.post("/rest/v1/rpc/send_message",
                       json={"to_username": "bob", "ciphertext": "deadbeef"},
                       headers=alice)
    msg_id = resp.json()["id"]

    inbox = client.get("/rest/v1/relay_messages", headers=bob).json()
    assert [m["id"] for m in inbox] == [msg_id]

    resp = client.post("/rest/v1/rpc/ack_messages", json={"ids": [msg_id]},
                       headers=bob)
    assert resp.json() == {"acked": 1}
    assert client.get("/rest/v1/relay_messages", headers=bob).json() == []


def test_rpc_error_shape_matches_postgrest(client):
    resp = client.post("/rest/v1/rpc/get_location",
                       json={"owner_username": "bob"},
                       headers=_bearer("alice"))
    assert resp.status_code == 404
    assert resp.json() == {"code": "PT404", "message": "location not available"}


def test_location_roundtrip(client):
    alice, bob = _bearer("alice"), _bearer("bob")
    client.post("/rest/v1/rpc/send_friend_request",
                json={"to_username": "bob"}, headers=alice)
    client.post("/rest/v1/rpc/accept_friend_request",
                json={"from_username": "alice"}, headers=bob)
    resp = client.post(
        "/rest/v1/rpc/put_location_blobs",
        json={"blobs": [{"friend_username": "bob", "ciphertext": "c1"}]},
        headers=alice)
    assert resp.json() == {"stored": 1}
    resp = client.post("/rest/v1/rpc/get_location",
                       json={"owner_username": "alice"}, headers=bob)
    assert resp.json()["ciphertext"] == "c1"


def test_auth_required_and_rejected(client):
    resp = client.post("/rest/v1/rpc/send_message",
                       json={"to_username": "bob", "ciphertext": "x"})
    assert resp.status_code == 401
    resp = client.get("/rest/v1/relay_messages",
                      headers={"Authorization": "Bearer garbage"})
    assert resp.status_code == 401


def test_directory_filter(client):
    rows = client.get("/rest/v1/directory?username=eq.alice").json()
    assert [r["username"] for r in rows] == ["alice"]
    assert len(client.get("/rest/v1/directory").json()) == 2


def test_offline_ticket_attestation_chain(client):
    ticket = client.post("/functions/v1/tickets", json={
        "event_id": "meshlink-demo", "buyer_pubkey": "cd" * 32}).json()
    resp = client.post("/functions/v1/attestation-token", json={
        "ticket_id": ticket["ticket_id"], "event_id": "meshlink-demo",
        "device_pubkey": "cd" * 32})
    body = resp.json()
    assert body["expires_at"] == ticket["expires_at"]
    claims = jwt.decode(body["token"], options={"verify_signature": False})
    assert claims["sub"] == "cd" * 32
    assert claims["eid"] == "meshlink-demo"

    pub = client.get("/functions/v1/attestation-public-key").json()
    assert len(pub["public_key"]) == 64
    assert pub["jwt_algorithm"] == "EdDSA"

    resp = client.post("/functions/v1/attestation-token", json={
        "ticket_id": ticket["ticket_id"], "event_id": "other-event",
        "device_pubkey": "cd" * 32})
    assert resp.status_code == 403


def test_auth_endpoints_need_uplink(client):
    resp = client.post("/auth/v1/token?grant_type=password",
                       json={"email": "a@b.c", "password": "pw"})
    assert resp.status_code == 503


def test_heartbeat_accepted_offline(client):
    resp = client.post("/rest/v1/heartbeats",
                       json={"node_id": "node-1", "payload": {"uptime_s": 5}})
    assert resp.status_code == 201
