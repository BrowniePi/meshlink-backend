"""Online mode: friend requests, E2EE message relay, sealed location, WS push.

Two verified accounts (ada, bob) drive every flow. The server must never see
plaintext — the "ciphertext" here is opaque base64 gibberish and the tests
assert it round-trips untouched.
"""
import secrets

import pytest


@pytest.fixture()
def emails(monkeypatch):
    sent: list[tuple[str, str, str]] = []

    class Capture:
        def send_verification_email(self, to, link):
            sent.append(("verify", to, link))

        def send_reset_email(self, to, link):
            sent.append(("reset", to, link))

    monkeypatch.setattr("app.auth.router.get_sender", lambda: Capture())
    return sent


def make_account(client, emails, username):
    body = {
        "email": f"{username}@example.com",
        "username": username,
        "password": "password123",
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    }
    assert client.post("/auth/signup", json=body).status_code == 201
    token = emails[-1][2].split("token=")[1]
    assert client.post("/auth/verify-email", json={"token": token}).status_code == 200
    res = client.post("/auth/login", json=body | {"password": "password123"})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture()
def ada(client, emails):
    return make_account(client, emails, "ada")


@pytest.fixture()
def bob(client, emails):
    return make_account(client, emails, "bob")


def befriend(client, ada, bob):
    assert client.post("/online/friend-requests", json={"to_username": "bob"},
                       headers=ada).status_code == 201
    assert client.post("/online/friend-requests/ada/accept",
                       headers=bob).status_code == 200


# --- friend requests -------------------------------------------------------

def test_friend_request_flow(client, ada, bob):
    res = client.post("/online/friend-requests", json={"to_username": "bob"},
                      headers=ada)
    assert res.status_code == 201
    assert res.json()["state"] == "pending"

    # bob sees it incoming, ada sees it outgoing
    assert client.get("/online/friend-requests", headers=bob).json()[
        "incoming"][0]["from_user"] == "ada"
    assert client.get("/online/friend-requests", headers=ada).json()[
        "outgoing"][0]["to_user"] == "bob"

    # accept returns the friend's keys and lands in the friendships mirror
    res = client.post("/online/friend-requests/ada/accept", headers=bob)
    assert res.status_code == 200
    assert res.json()["friend"]["username"] == "ada"
    rows = client.get("/friendships/ada").json()["friendships"]
    assert rows[0]["state"] == "friends"

    # pending lists are now empty on both sides
    assert client.get("/online/friend-requests", headers=bob).json()["incoming"] == []
    assert client.get("/online/friend-requests", headers=ada).json()["outgoing"] == []


def test_friend_request_decline_and_rerequest(client, ada, bob):
    client.post("/online/friend-requests", json={"to_username": "bob"}, headers=ada)
    assert client.post("/online/friend-requests/ada/decline",
                       headers=bob).status_code == 200
    assert client.get("/online/friend-requests", headers=bob).json()["incoming"] == []
    # a declined request can be re-sent
    res = client.post("/online/friend-requests", json={"to_username": "bob"},
                      headers=ada)
    assert res.status_code == 201 and res.json()["state"] == "pending"


def test_friend_request_guards(client, ada, bob):
    # no auth
    assert client.post("/online/friend-requests",
                       json={"to_username": "bob"}).status_code == 401
    # unknown target
    assert client.post("/online/friend-requests", json={"to_username": "ghost"},
                       headers=ada).status_code == 404
    # self-friending
    assert client.post("/online/friend-requests", json={"to_username": "ada"},
                       headers=ada).status_code == 400
    # already friends
    befriend(client, ada, bob)
    assert client.post("/online/friend-requests", json={"to_username": "bob"},
                       headers=ada).status_code == 409
    # accepting a request that doesn't exist
    assert client.post("/online/friend-requests/bob/accept",
                       headers=ada).status_code == 404


def test_friend_request_idempotent_while_pending(client, ada, bob):
    first = client.post("/online/friend-requests", json={"to_username": "bob"},
                        headers=ada).json()
    second = client.post("/online/friend-requests", json={"to_username": "bob"},
                         headers=ada).json()
    assert first == second
    assert len(client.get("/online/friend-requests",
                          headers=bob).json()["incoming"]) == 1


# --- E2EE message relay ----------------------------------------------------

def test_message_relay_roundtrip(client, ada, bob):
    befriend(client, ada, bob)
    blob = secrets.token_urlsafe(64)  # opaque to the server

    res = client.post("/online/messages",
                      json={"to_username": "bob", "ciphertext": blob},
                      headers=ada)
    assert res.status_code == 201
    msg_id = res.json()["id"]

    inbox = client.get("/online/messages", headers=bob).json()
    assert inbox["count"] == 1
    assert inbox["messages"][0]["ciphertext"] == blob  # untouched
    assert inbox["messages"][0]["from_user"] == "ada"

    # ack deletes; second poll is empty
    assert client.post("/online/messages/ack", json={"ids": [msg_id]},
                       headers=bob).json()["acked"] == 1
    assert client.get("/online/messages", headers=bob).json()["count"] == 0


def test_message_requires_mutual_friendship(client, ada, bob):
    # not friends yet
    res = client.post("/online/messages",
                      json={"to_username": "bob", "ciphertext": "x"},
                      headers=ada)
    assert res.status_code == 403
    # a pending request is still not friendship
    client.post("/online/friend-requests", json={"to_username": "bob"}, headers=ada)
    assert client.post("/online/messages",
                       json={"to_username": "bob", "ciphertext": "x"},
                       headers=ada).status_code == 403


def test_ack_cannot_delete_someone_elses_message(client, ada, bob):
    befriend(client, ada, bob)
    msg_id = client.post("/online/messages",
                         json={"to_username": "bob", "ciphertext": "x"},
                         headers=ada).json()["id"]
    # ada acking bob's inbox does nothing
    assert client.post("/online/messages/ack", json={"ids": [msg_id]},
                       headers=ada).json()["acked"] == 0
    assert client.get("/online/messages", headers=bob).json()["count"] == 1


# --- sealed location -------------------------------------------------------

def test_location_blob_lifecycle(client, ada, bob):
    befriend(client, ada, bob)
    blob = secrets.token_urlsafe(32)

    # before any upload: uniformly unavailable
    assert client.get("/online/location/ada", headers=bob).status_code == 404

    # ada shares with bob
    res = client.put("/online/location",
                     json={"blobs": [{"friend_username": "bob",
                                      "ciphertext": blob}]},
                     headers=ada)
    assert res.status_code == 200 and res.json()["stored"] == 1
    got = client.get("/online/location/ada", headers=bob)
    assert got.status_code == 200
    assert got.json()["ciphertext"] == blob
    assert isinstance(got.json()["updated_at"], int)

    # blob is per-friend: ada can't fetch her own, and a third party gets 404
    assert client.get("/online/location/ada", headers=ada).status_code == 404

    # empty upload revokes everyone
    client.put("/online/location", json={"blobs": []}, headers=ada)
    assert client.get("/online/location/ada", headers=bob).status_code == 404


def test_location_upload_is_latest_only(client, ada, bob):
    befriend(client, ada, bob)
    for i in range(3):
        client.put("/online/location",
                   json={"blobs": [{"friend_username": "bob",
                                    "ciphertext": f"blob-{i}"}]},
                   headers=ada)
    assert client.get("/online/location/ada",
                      headers=bob).json()["ciphertext"] == "blob-2"
    # storage holds exactly one row for the pair — no history
    from app.directory.store import connect_local
    with connect_local() as db:
        rows = db.execute("SELECT COUNT(*) FROM location_blobs").fetchone()
        assert rows[0] == 1


def test_no_plaintext_location_columns(client):
    """Deliberate relaxation of the old no-location invariant: the ONLY
    location table is ciphertext-only. If someone adds a lat/lon/coord column
    the server could read, this fails loudly."""
    from app.directory.store import connect_local
    with connect_local() as db:
        cols = [r[1] for r in db.execute(
            "PRAGMA table_info(location_blobs)").fetchall()]
        assert sorted(cols) == ["ciphertext", "friend_user", "owner_user",
                                "updated_at"]


# --- WebSocket push --------------------------------------------------------

def get_ws_token(client, username):
    """Access token straight from a login response header set."""
    # headers fixture stores "Bearer <jwt>"
    return username["Authorization"].removeprefix("Bearer ")


def test_ws_rejects_bad_token(client):
    from starlette.testclient import WebSocketDenialResponse, WebSocketDisconnect
    with pytest.raises((WebSocketDenialResponse, WebSocketDisconnect)):
        with client.websocket_connect("/online/ws?token=garbage") as ws:
            ws.receive_json()


def test_ws_pushes_message_and_friend_events(client, ada, bob):
    befriend(client, ada, bob)
    token = get_ws_token(client, bob)
    with client.websocket_connect(f"/online/ws?token={token}") as ws:
        client.post("/online/messages",
                    json={"to_username": "bob", "ciphertext": "sealed"},
                    headers=ada)
        event = ws.receive_json()
        assert event["type"] == "message"
        assert event["from_user"] == "ada"
        assert event["ciphertext"] == "sealed"


def test_ws_pushes_friend_request(client, ada, bob):
    token = get_ws_token(client, bob)
    with client.websocket_connect(f"/online/ws?token={token}") as ws:
        client.post("/online/friend-requests", json={"to_username": "bob"},
                    headers=ada)
        event = ws.receive_json()
        assert event["type"] == "friend_request"
        assert event["from_user"] == "ada"
