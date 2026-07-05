PUBKEY = "ab" * 32  # 64 hex chars


def buy(client, event_id="test-event-001", pubkey=PUBKEY):
    return client.post("/tickets", json={"event_id": event_id, "buyer_pubkey": pubkey})


def test_purchase_creates_ticket(client):
    resp = buy(client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["event_id"] == "test-event-001"
    assert body["buyer_pubkey"] == PUBKEY
    assert body["expires_at"] > body["issued_at"]
    assert len(body["ticket_id"]) == 32


def test_purchase_rejects_malformed_pubkey(client):
    resp = buy(client, pubkey="not-a-key")
    assert resp.status_code == 422


def test_validity_ok(client):
    ticket_id = buy(client).json()["ticket_id"]
    resp = client.get(f"/tickets/{ticket_id}/validity", params={"event_id": "test-event-001"})
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "reason": None}


def test_validity_unknown_ticket_404(client):
    resp = client.get("/tickets/deadbeef/validity", params={"event_id": "test-event-001"})
    assert resp.status_code == 404


def test_validity_wrong_event(client):
    ticket_id = buy(client).json()["ticket_id"]
    resp = client.get(f"/tickets/{ticket_id}/validity", params={"event_id": "other-event"})
    assert resp.json()["valid"] is False
    assert "different event" in resp.json()["reason"]


def test_validity_expired(client, monkeypatch):
    monkeypatch.setenv("MESHLINK_TICKET_TTL_S", "0")
    ticket_id = buy(client).json()["ticket_id"]
    resp = client.get(f"/tickets/{ticket_id}/validity", params={"event_id": "test-event-001"})
    assert resp.json()["valid"] is False
    assert resp.json()["reason"] == "ticket expired"
