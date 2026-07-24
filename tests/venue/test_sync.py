import json

import httpx

from venue import domain
from venue.sync import SyncWorker

from helpers import seed_user


class FakeClient:
    """Records PostgREST calls and answers with scripted responses."""

    def __init__(self, responses=None):
        self.calls = []
        self.responses = responses or {}

    def _respond(self, method, url):
        key = (method, url.split("supabase.co")[-1])
        status, body = self.responses.get(key, (200, []))
        return httpx.Response(status, json=body,
                              request=httpx.Request(method, url))

    def request(self, method, url, params=None, json=None, headers=None):
        self.calls.append({"method": method, "url": url, "params": params,
                           "json": json, "headers": headers})
        return self._respond(method, url)

    def get(self, url, headers=None, timeout=None):
        self.calls.append({"method": "GET", "url": url, "headers": headers})
        return self._respond("GET", url)


def _worker(db, responses=None):
    return SyncWorker(db, client=FakeClient(responses))


def calls_of(worker, fragment):
    return [c for c in worker.client.calls if fragment in c["url"]]


def test_replay_outbox_order_and_shapes(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    domain.send_friend_request(db, "alice", "bob")
    domain.accept_friend_request(db, "bob", "alice")
    msg = domain.send_message(db, "alice", "bob", "deadbeef")
    domain.ack_messages(db, "bob", [msg["id"]])

    worker = _worker(db)
    assert worker.replay_outbox() is True
    assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0

    calls = calls_of(worker, "/rest/v1/")
    paths = [(c["method"], c["url"].split(".co")[-1]) for c in calls]
    assert paths == [
        ("POST", "/rest/v1/friend_requests"),
        ("PATCH", "/rest/v1/friend_requests"),
        ("POST", "/rest/v1/friendships"),
        ("POST", "/rest/v1/relay_messages"),
        ("DELETE", "/rest/v1/relay_messages"),
    ]
    # Service role on every replayed write.
    assert all(c["headers"]["apikey"] == "service-key" for c in calls)
    # The resolve targets only the still-pending row.
    patch = calls[1]
    assert patch["params"]["state"] == "eq.pending"
    assert patch["json"]["state"] == "accepted"
    # Ack deletes scoped to the recipient.
    delete = calls[4]
    assert delete["params"]["to_user"] == "eq.bob"
    assert msg["id"] in delete["params"]["id"]


def test_replay_drops_permanent_failures_keeps_transient(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    domain.send_friend_request(db, "alice", "bob")

    worker = _worker(db, {("POST", "/rest/v1/friend_requests"): (500, {})})
    assert worker.replay_outbox() is False  # transient: kept
    assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1

    worker = _worker(db, {("POST", "/rest/v1/friend_requests"): (409, {})})
    assert worker.replay_outbox() is True  # permanent: dropped, drained
    assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0


def test_put_location_replay_deletes_then_inserts(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    domain.put_location_blobs(db, "alice", [
        {"friend_username": "bob", "ciphertext": "c1"}])
    worker = _worker(db)
    assert worker.replay_outbox() is True
    paths = [(c["method"], c["url"].split(".co")[-1])
             for c in calls_of(worker, "/rest/v1/location_blobs")]
    assert paths == [("DELETE", "/rest/v1/location_blobs"),
                     ("POST", "/rest/v1/location_blobs")]


def test_pull_down_replaces_tables(db):
    rows = [{"username": "carol", "curve25519_pub": "aa" * 32,
             "ed25519_pub": "bb" * 32, "created_at": 5}]
    responses = {("GET", f"/rest/v1/{t}"): (200, [])
                 for t in ("friendships", "friend_requests", "relay_messages",
                           "events", "tickets")}
    responses[("GET", "/rest/v1/profiles")] = (200, rows)
    seed_user(db, "stale-user")
    worker = _worker(db, responses)
    worker.pull_down()
    assert [r["username"] for r in domain.directory(db)] == ["carol"]


def test_probe_flips_online(db):
    worker = _worker(db, {("GET", "/auth/v1/health"): (200, {"status": "ok"})})
    assert worker.probe() is True
    worker = _worker(db, {("GET", "/auth/v1/health"): (503, {})})
    assert worker.probe() is False


# --- operator-triggered directory sync ------------------------------------------

def _profile(username, curve="aa", ed="bb", created=1000):
    return {"username": username, "curve25519_pub": curve * 32,
            "ed25519_pub": ed * 32, "created_at": created}


def _profiles_response(rows):
    return {("GET", "/rest/v1/profiles"): (200, rows)}


def test_sync_profiles_reports_added_updated_unchanged(db):
    seed_user(db, "alice")                       # unchanged
    seed_user(db, "bob")                         # will change key
    worker = _worker(db, _profiles_response([
        _profile("alice"),
        _profile("bob", curve="cc"),
        _profile("carol"),
    ]))
    worker.online = True

    result = worker.sync_profiles()
    assert result["added"] == 1
    assert result["updated"] == 1
    assert result["unchanged"] == 1
    assert result["master_total"] == 3

    names = [r[0] for r in db.execute(
        "SELECT username FROM profiles ORDER BY username").fetchall()]
    assert names == ["alice", "bob", "carol"]
    assert db.execute("SELECT curve25519_pub FROM profiles WHERE username='bob'"
                      ).fetchone()[0] == "cc" * 32


def test_sync_profiles_is_idempotent(db):
    worker = _worker(db, _profiles_response([_profile("alice")]))
    worker.online = True

    worker.sync_profiles()
    second = worker.sync_profiles()
    assert (second["added"], second["updated"], second["unchanged"]) == (0, 0, 1)


def test_sync_profiles_never_empties_the_directory(db):
    # Upsert, not delete-then-insert: phones read this table while it syncs.
    seed_user(db, "alice")
    worker = _worker(db, _profiles_response([]))
    worker.online = True

    worker.sync_profiles()
    assert db.execute("SELECT COUNT(*) FROM profiles").fetchone()[0] == 1


def test_sync_profiles_requires_the_uplink(db):
    import pytest

    from venue.sync import UplinkDown

    worker = _worker(db, {("GET", "/auth/v1/health"): (503, {})})
    worker.online = False
    with pytest.raises(UplinkDown):
        worker.sync_profiles()
