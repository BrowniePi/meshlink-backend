"""Accounts, directory resolution, and the friendship mirror."""
import secrets


def make_account(username="ada"):
    return {
        "username": username,
        "curve25519_pub": secrets.token_hex(32),
        "ed25519_pub": secrets.token_hex(32),
    }


def test_account_registration(client):
    body = make_account()
    res = client.post("/account", json=body)
    assert res.status_code == 201
    data = res.json()
    assert data["username"] == "ada"
    assert data["curve25519_pub"] == body["curve25519_pub"]
    assert data["ed25519_pub"] == body["ed25519_pub"]
    assert data["created_at"] > 0


def test_duplicate_username_rejected(client):
    client.post("/account", json=make_account("ada"))
    res = client.post("/account", json=make_account("ada"))
    assert res.status_code == 409


def test_invalid_username_rejected(client):
    for bad in ["", "Ada", "has space", "x" * 33, "emoji🙂"]:
        res = client.post("/account", json=make_account(bad))
        assert res.status_code == 422, bad


def test_invalid_pubkey_rejected(client):
    body = make_account()
    body["ed25519_pub"] = "zz" * 32
    assert client.post("/account", json=body).status_code == 422
    body = make_account()
    body["curve25519_pub"] = "ab" * 31
    assert client.post("/account", json=body).status_code == 422


def test_directory_resolve(client):
    body = make_account("grace")
    client.post("/account", json=body)
    res = client.get("/directory/grace")
    assert res.status_code == 200
    assert res.json()["ed25519_pub"] == body["ed25519_pub"]


def test_directory_unknown_user_404(client):
    assert client.get("/directory/nobody").status_code == 404


def test_directory_bulk_sync(client):
    for name in ["ada", "grace", "alan"]:
        client.post("/account", json=make_account(name))
    res = client.get("/directory/sync")
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 3
    assert [u["username"] for u in data["users"]] == ["ada", "alan", "grace"]
    # event_id accepted (node passes it) but unused
    assert client.get("/directory/sync?event_id=test-event-001").status_code == 200


def test_friendship_mirror_upsert_and_canonical_order(client):
    client.post("/account", json=make_account("bob"))
    client.post("/account", json=make_account("ada"))
    res = client.post("/friendships", json={
        "user_a": "bob", "user_b": "ada", "state": "friends",
        "a_shares_loc": True, "b_shares_loc": False,
    })
    assert res.status_code == 200
    row = res.json()
    # canonical pair: flags follow their user when the pair is flipped
    assert (row["user_a"], row["user_b"]) == ("ada", "bob")
    assert row["a_shares_loc"] is False   # ada's flag
    assert row["b_shares_loc"] is True    # bob's flag

    # update, phone-authoritative state overwrites
    client.post("/friendships", json={
        "user_a": "ada", "user_b": "bob", "state": "revoked",
        "a_shares_loc": False, "b_shares_loc": False,
    })
    res = client.get("/friendships/ada")
    assert res.json()["count"] == 1
    assert res.json()["friendships"][0]["state"] == "revoked"


def test_friendship_mirror_unknown_user_404(client):
    client.post("/account", json=make_account("ada"))
    res = client.post("/friendships", json={
        "user_a": "ada", "user_b": "ghost", "state": "friends",
    })
    assert res.status_code == 404


def test_no_location_columns_anywhere(client):
    """Invariant: backend holds identity + social graph only. If someone adds
    a lat/lon/location column to the directory schema this fails loudly."""
    from app.directory.store import connect_local

    with connect_local() as db:
        for table in ("users", "friendships", "accounts", "email_tokens",
                      "refresh_tokens"):
            cols = [r[1] for r in db.execute(f"PRAGMA table_info({table})").fetchall()]
            assert not any("lat" in c or "lon" in c or "location" in c or "coord" in c
                           for c in cols), cols
