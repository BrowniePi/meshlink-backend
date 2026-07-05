import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PUBKEY = "cd" * 32
EVENT = "test-event-001"


def buy_and_request_token(client, event_id=EVENT, device_pubkey=PUBKEY, **overrides):
    ticket = client.post(
        "/tickets", json={"event_id": event_id, "buyer_pubkey": PUBKEY}
    ).json()
    body = {"ticket_id": ticket["ticket_id"], "event_id": event_id,
            "device_pubkey": device_pubkey, **overrides}
    return client.post("/attestation/token", json=body)


def verify(client, token: str) -> dict:
    pub_hex = client.get("/attestation/public-key").json()["public_key"]
    pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
    return jwt.decode(token, pub, algorithms=["EdDSA"])


def test_valid_ticket_yields_verifiable_token(client):
    resp = buy_and_request_token(client)
    assert resp.status_code == 200
    claims = verify(client, resp.json()["token"])
    assert claims["sub"] == PUBKEY
    assert claims["eid"] == EVENT
    assert claims["exp"] == resp.json()["expires_at"]
    assert claims["iat"] <= claims["exp"]


def test_token_fits_message_payload_cap(client):
    # The compact JWT is presented to nodes inside a MeshLink message payload,
    # which docs/message-format.md caps at 321 bytes.
    token = buy_and_request_token(client).json()["token"]
    assert len(token.encode()) <= 321


def test_nonexistent_ticket_rejected(client):
    resp = client.post("/attestation/token", json={
        "ticket_id": "deadbeef", "event_id": EVENT, "device_pubkey": PUBKEY})
    assert resp.status_code == 404


def test_wrong_event_rejected(client):
    ticket = client.post(
        "/tickets", json={"event_id": EVENT, "buyer_pubkey": PUBKEY}
    ).json()
    resp = client.post("/attestation/token", json={
        "ticket_id": ticket["ticket_id"], "event_id": "other-event",
        "device_pubkey": PUBKEY})
    assert resp.status_code == 403


def test_mismatched_device_key_rejected(client):
    resp = buy_and_request_token(client, device_pubkey="ef" * 32)
    assert resp.status_code == 403
    assert "does not match" in resp.json()["detail"]


def test_expired_ticket_rejected(client, monkeypatch):
    monkeypatch.setenv("MESHLINK_TICKET_TTL_S", "0")
    resp = buy_and_request_token(client)
    assert resp.status_code == 403
    assert resp.json()["detail"] == "ticket expired"


def test_token_signed_by_organiser_key_only(client):
    """A token signed by any other key must fail verification."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    forged = jwt.encode({"sub": PUBKEY, "eid": EVENT}, Ed25519PrivateKey.generate(),
                        algorithm="EdDSA")
    pub_hex = client.get("/attestation/public-key").json()["public_key"]
    pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
    try:
        jwt.decode(forged, pub, algorithms=["EdDSA"])
        raise AssertionError("forged token verified")
    except jwt.InvalidSignatureError:
        pass
