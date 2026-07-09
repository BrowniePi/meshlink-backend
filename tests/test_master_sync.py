"""POST /admin/sync-from-master: auth gating and idempotent upsert."""
import time

import pytest
from fastapi.testclient import TestClient

from app.directory.dbx import connect

ADMIN_TOKEN = "test-admin-token"
AUTH = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


@pytest.fixture()
def master_url(tmp_path) -> str:
    return str(tmp_path / "master.db")


@pytest.fixture()
def client(tmp_path, monkeypatch, master_url) -> TestClient:
    monkeypatch.setenv("MESHLINK_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("MESHLINK_ORGANISER_KEY", str(tmp_path / "organiser_key.hex"))
    monkeypatch.setenv("MASTER_DB_URL", master_url)
    monkeypatch.setenv("MESHLINK_ADMIN_TOKEN", ADMIN_TOKEN)

    from app.main import create_app

    return TestClient(create_app())


def seed_master(master_url, users):
    now = int(time.time())
    with connect(master_url) as db:
        for name, curve, ed in users:
            db.execute(
                "INSERT INTO users (username, curve25519_pub, ed25519_pub, created_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (username) DO UPDATE SET"
                " curve25519_pub = excluded.curve25519_pub,"
                " ed25519_pub = excluded.ed25519_pub",
                (name, curve, ed, now),
            )
        db.commit()


def test_unauthenticated_rejected(client):
    assert client.post("/admin/sync-from-master").status_code == 401
    bad = {"Authorization": "Bearer wrong-token"}
    assert client.post("/admin/sync-from-master", headers=bad).status_code == 401


def test_disabled_without_admin_token(tmp_path, monkeypatch):
    monkeypatch.setenv("MESHLINK_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("MESHLINK_ORGANISER_KEY", str(tmp_path / "k.hex"))
    monkeypatch.delenv("MESHLINK_ADMIN_TOKEN", raising=False)

    from app.main import create_app

    client = TestClient(create_app())
    assert client.post("/admin/sync-from-master", headers=AUTH).status_code == 503


def test_sync_upserts_and_is_idempotent(client, master_url):
    seed_master(master_url, [("ada", "aa" * 32, "ab" * 32),
                             ("grace", "ba" * 32, "bb" * 32)])

    res = client.post("/admin/sync-from-master", headers=AUTH)
    assert res.status_code == 200
    body = res.json()
    assert (body["added"], body["updated"], body["unchanged"]) == (2, 0, 0)
    assert body["master_total"] == 2
    assert body["synced_at"] > 0

    # second run: nothing changes — idempotent
    body = client.post("/admin/sync-from-master", headers=AUTH).json()
    assert (body["added"], body["updated"], body["unchanged"]) == (0, 0, 2)

    # synced users are resolvable through the local directory
    assert client.get("/directory/ada").json()["ed25519_pub"] == "ab" * 32


def test_sync_updates_changed_rows_only(client, master_url):
    seed_master(master_url, [("ada", "aa" * 32, "ab" * 32),
                             ("grace", "ba" * 32, "bb" * 32)])
    client.post("/admin/sync-from-master", headers=AUTH)

    seed_master(master_url, [("ada", "cc" * 32, "cd" * 32)])  # key rotation
    body = client.post("/admin/sync-from-master", headers=AUTH).json()
    assert body["added"] == 0
    assert body["updated"] == 1
    assert client.get("/directory/ada").json()["curve25519_pub"] == "cc" * 32


def test_sync_preserves_locally_registered_users(client, master_url):
    seed_master(master_url, [("ada", "aa" * 32, "ab" * 32)])
    client.post("/account", json={
        "username": "walkup",
        "curve25519_pub": "dd" * 32,
        "ed25519_pub": "de" * 32,
    })
    client.post("/admin/sync-from-master", headers=AUTH)
    # sync is additive: a user registered at the event, unknown to the master,
    # survives the pull
    assert client.get("/directory/walkup").status_code == 200
    assert client.get("/directory/sync").json()["count"] == 2
