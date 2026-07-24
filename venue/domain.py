"""Offline domain logic: the same semantics as the Supabase RPCs, on SQLite.

Every mutating call appends a semantic op to the outbox in the same
transaction, so replay order matches local commit order. Error statuses match
the PTxxx codes the cloud RPCs raise (PostgREST error bodies use "message").
"""
import json
import secrets
import sqlite3
import time


class VenueError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _now() -> int:
    return int(time.time())


def _enqueue(db: sqlite3.Connection, op: str, payload: dict) -> None:
    db.execute(
        "INSERT INTO outbox (op, payload, created_at) VALUES (?, ?, ?)",
        (op, json.dumps(payload), _now()),
    )


def _friendship_state(db: sqlite3.Connection, user_a: str, user_b: str) -> str | None:
    a, b = (user_a, user_b) if user_a <= user_b else (user_b, user_a)
    row = db.execute(
        "SELECT state FROM friendships WHERE user_a = ? AND user_b = ?", (a, b)
    ).fetchone()
    return row[0] if row else None


def _upsert_friendship(db: sqlite3.Connection, user_a: str, user_b: str,
                       state: str, a_shares: bool, b_shares: bool,
                       now: int) -> dict:
    if user_a <= user_b:
        a, b, a_s, b_s = user_a, user_b, a_shares, b_shares
    else:
        a, b, a_s, b_s = user_b, user_a, b_shares, a_shares
    db.execute(
        "INSERT INTO friendships (user_a, user_b, state, a_shares_loc,"
        " b_shares_loc, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (user_a, user_b) DO UPDATE SET state = excluded.state,"
        " a_shares_loc = excluded.a_shares_loc,"
        " b_shares_loc = excluded.b_shares_loc,"
        " updated_at = excluded.updated_at",
        (a, b, state, int(a_s), int(b_s), now),
    )
    row = {"user_a": a, "user_b": b, "state": state,
           "a_shares_loc": bool(a_s), "b_shares_loc": bool(b_s),
           "updated_at": now}
    _enqueue(db, "upsert_friendship", row)
    return row


def _user_exists(db: sqlite3.Connection, username: str) -> bool:
    return db.execute(
        "SELECT 1 FROM profiles WHERE username = ?", (username,)
    ).fetchone() is not None


# --- RPC equivalents ---------------------------------------------------------

def send_friend_request(db: sqlite3.Connection, me: str, to_username: str) -> dict:
    if to_username == me:
        raise VenueError(400, "cannot friend yourself")
    if not _user_exists(db, to_username):
        raise VenueError(404, "unknown username")
    if _friendship_state(db, me, to_username) == "friends":
        raise VenueError(409, "already friends")
    now = _now()
    row = db.execute(
        "SELECT state, created_at FROM friend_requests"
        " WHERE from_user = ? AND to_user = ?", (me, to_username)
    ).fetchone()
    if row and row[0] == "pending":
        return {"from_user": me, "to_user": to_username, "state": "pending",
                "created_at": row[1]}
    db.execute(
        "INSERT INTO friend_requests (from_user, to_user, state, created_at,"
        " updated_at) VALUES (?, ?, 'pending', ?, ?)"
        " ON CONFLICT (from_user, to_user) DO UPDATE SET"
        " state = excluded.state, created_at = excluded.created_at,"
        " updated_at = excluded.updated_at",
        (me, to_username, now, now),
    )
    _enqueue(db, "friend_request",
             {"from_user": me, "to_user": to_username, "created_at": now})
    db.commit()
    return {"from_user": me, "to_user": to_username, "state": "pending",
            "created_at": now}


def get_friend_requests(db: sqlite3.Connection, me: str) -> dict:
    incoming = db.execute(
        "SELECT from_user, created_at FROM friend_requests"
        " WHERE to_user = ? AND state = 'pending' ORDER BY created_at", (me,)
    ).fetchall()
    outgoing = db.execute(
        "SELECT to_user, created_at FROM friend_requests"
        " WHERE from_user = ? AND state = 'pending' ORDER BY created_at", (me,)
    ).fetchall()
    return {
        "incoming": [{"from_user": r[0], "created_at": r[1]} for r in incoming],
        "outgoing": [{"to_user": r[0], "created_at": r[1]} for r in outgoing],
    }


def _resolve_request(db: sqlite3.Connection, from_user: str, me: str,
                     state: str, now: int) -> None:
    cur = db.execute(
        "UPDATE friend_requests SET state = ?, updated_at = ?"
        " WHERE from_user = ? AND to_user = ? AND state = 'pending'",
        (state, now, from_user, me),
    )
    if cur.rowcount != 1:
        raise VenueError(404, "no pending request")
    _enqueue(db, "resolve_request",
             {"from_user": from_user, "to_user": me, "state": state,
              "updated_at": now})


def accept_friend_request(db: sqlite3.Connection, me: str, from_username: str) -> dict:
    now = _now()
    _resolve_request(db, from_username, me, "accepted", now)
    # Preserve share flags if the pair had a prior row (revoked re-friending).
    a, b = (from_username, me) if from_username <= me else (me, from_username)
    prior = db.execute(
        "SELECT a_shares_loc, b_shares_loc FROM friendships"
        " WHERE user_a = ? AND user_b = ?", (a, b)
    ).fetchone()
    _upsert_friendship(db, a, b, "friends",
                       bool(prior[0]) if prior else False,
                       bool(prior[1]) if prior else False, now)
    friend = db.execute(
        "SELECT username, curve25519_pub, ed25519_pub, created_at"
        " FROM profiles WHERE username = ?", (from_username,)
    ).fetchone()
    db.commit()
    return {"friend": None if friend is None else {
        "username": friend[0], "curve25519_pub": friend[1],
        "ed25519_pub": friend[2], "created_at": friend[3]}}


def decline_friend_request(db: sqlite3.Connection, me: str, from_username: str) -> dict:
    _resolve_request(db, from_username, me, "declined", _now())
    db.commit()
    return {"declined": from_username}


def send_message(db: sqlite3.Connection, me: str, to_username: str,
                 ciphertext: str) -> dict:
    if not 1 <= len(ciphertext) <= 16384:
        raise VenueError(400, "invalid ciphertext")
    if _friendship_state(db, me, to_username) != "friends":
        raise VenueError(403, "not friends")
    now = _now()
    msg_id = secrets.token_hex(16)
    db.execute(
        "INSERT INTO relay_messages (id, from_user, to_user, ciphertext,"
        " created_at) VALUES (?, ?, ?, ?, ?)",
        (msg_id, me, to_username, ciphertext, now),
    )
    _enqueue(db, "send_message",
             {"id": msg_id, "from_user": me, "to_user": to_username,
              "ciphertext": ciphertext, "created_at": now})
    db.commit()
    return {"id": msg_id, "created_at": now}


def inbox(db: sqlite3.Connection, me: str) -> list[dict]:
    rows = db.execute(
        "SELECT id, from_user, to_user, ciphertext, created_at"
        " FROM relay_messages WHERE to_user = ? ORDER BY created_at, id", (me,)
    ).fetchall()
    return [{"id": r[0], "from_user": r[1], "to_user": r[2],
             "ciphertext": r[3], "created_at": r[4]} for r in rows]


def ack_messages(db: sqlite3.Connection, me: str, ids: list[str]) -> dict:
    if len(ids) > 500:
        raise VenueError(400, "too many ids")
    removed = 0
    for msg_id in ids:
        cur = db.execute(
            "DELETE FROM relay_messages WHERE id = ? AND to_user = ?",
            (msg_id, me),
        )
        removed += cur.rowcount
    if ids:
        _enqueue(db, "ack_messages", {"to_user": me, "ids": ids})
    db.commit()
    return {"acked": removed}


def put_location_blobs(db: sqlite3.Connection, me: str, blobs: list[dict]) -> dict:
    if len(blobs) > 500:
        raise VenueError(400, "too many blobs")
    now = _now()
    db.execute("DELETE FROM location_blobs WHERE owner_user = ?", (me,))
    for blob in blobs:
        ciphertext = blob.get("ciphertext", "")
        if not 1 <= len(ciphertext) <= 16384:
            raise VenueError(400, "invalid ciphertext")
        db.execute(
            "INSERT INTO location_blobs (owner_user, friend_user, ciphertext,"
            " updated_at) VALUES (?, ?, ?, ?)",
            (me, blob["friend_username"], ciphertext, now),
        )
    # Latest-only: a newer replace-all supersedes any queued one.
    db.execute(
        "DELETE FROM outbox WHERE op = 'put_location'"
        " AND json_extract(payload, '$.owner') = ?", (me,),
    )
    _enqueue(db, "put_location", {"owner": me, "blobs": blobs, "updated_at": now})
    db.commit()
    return {"stored": len(blobs)}


def get_location(db: sqlite3.Connection, me: str, owner_username: str) -> dict:
    row = db.execute(
        "SELECT ciphertext, updated_at FROM location_blobs"
        " WHERE owner_user = ? AND friend_user = ?", (owner_username, me)
    ).fetchone()
    if row is None:
        # Uniform 404: unknown / not-sharing / never-shared are identical.
        raise VenueError(404, "location not available")
    return {"ciphertext": row[0], "updated_at": row[1]}


def mirror_friendship(db: sqlite3.Connection, me: str, user_a: str, user_b: str,
                      state: str, a_shares_loc: bool, b_shares_loc: bool) -> dict:
    if me not in (user_a, user_b):
        raise VenueError(403, "not your friendship")
    if state not in ("requested", "pending", "friends", "revoked"):
        raise VenueError(400, "invalid state")
    if not (_user_exists(db, user_a) and _user_exists(db, user_b)):
        raise VenueError(404, "unknown username")
    row = _upsert_friendship(db, user_a, user_b, state, a_shares_loc,
                             b_shares_loc, _now())
    db.commit()
    return row


def username_available(db: sqlite3.Connection, name: str) -> bool:
    return not _user_exists(db, name.lower())


def friendships_of(db: sqlite3.Connection, me: str) -> list[dict]:
    rows = db.execute(
        "SELECT user_a, user_b, state, a_shares_loc, b_shares_loc, updated_at"
        " FROM friendships WHERE user_a = ? OR user_b = ?"
        " ORDER BY user_a, user_b", (me, me)
    ).fetchall()
    return [{"user_a": r[0], "user_b": r[1], "state": r[2],
             "a_shares_loc": bool(r[3]), "b_shares_loc": bool(r[4]),
             "updated_at": r[5]} for r in rows]


def directory(db: sqlite3.Connection, username: str | None = None) -> list[dict]:
    if username is not None:
        rows = db.execute(
            "SELECT username, curve25519_pub, ed25519_pub, created_at"
            " FROM profiles WHERE username = ?", (username,)
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT username, curve25519_pub, ed25519_pub, created_at"
            " FROM profiles ORDER BY username"
        ).fetchall()
    return [{"username": r[0], "curve25519_pub": r[1], "ed25519_pub": r[2],
             "created_at": r[3]} for r in rows]


def list_events(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        "SELECT event_id, name FROM events ORDER BY event_id"
    ).fetchall()
    return [{"event_id": r[0], "name": r[1]} for r in rows]


def create_ticket(db: sqlite3.Connection, ticket: dict) -> None:
    db.execute(
        "INSERT INTO tickets (ticket_id, event_id, buyer_pubkey, issued_at,"
        " expires_at) VALUES (?, ?, ?, ?, ?)",
        (ticket["ticket_id"], ticket["event_id"], ticket["buyer_pubkey"],
         ticket["issued_at"], ticket["expires_at"]),
    )
    _enqueue(db, "ticket", ticket)
    db.commit()


def get_ticket(db: sqlite3.Connection, ticket_id: str) -> dict | None:
    row = db.execute(
        "SELECT ticket_id, event_id, buyer_pubkey, issued_at, expires_at"
        " FROM tickets WHERE ticket_id = ?", (ticket_id,)
    ).fetchone()
    if row is None:
        return None
    return {"ticket_id": row[0], "event_id": row[1], "buyer_pubkey": row[2],
            "issued_at": row[3], "expires_at": row[4]}


def record_heartbeat(db: sqlite3.Connection, node_id: str, payload: dict,
                     retain_per_node: int = 50) -> int:
    """Store the beat locally and queue it for the cloud.

    Storing locally is what lets the NOC render with the uplink down; the
    outbox copy is what eventually reaches the Supabase heartbeats table.
    """
    received_at = _now()
    db.execute(
        "INSERT INTO heartbeats (node_id, payload, received_at)"
        " VALUES (?, ?, ?)",
        (node_id, json.dumps(payload), received_at),
    )
    # Telemetry is unbounded and the venue box is a Pi — keep a short tail per
    # node and drop the rest. The portal only ever reads the newest row.
    db.execute(
        "DELETE FROM heartbeats WHERE node_id = ? AND id NOT IN"
        " (SELECT id FROM heartbeats WHERE node_id = ?"
        "  ORDER BY received_at DESC, id DESC LIMIT ?)",
        (node_id, node_id, max(1, retain_per_node)),
    )
    _enqueue(db, "heartbeat",
             {"node_id": node_id, "payload": payload,
              "received_at": received_at})
    db.commit()
    return received_at


def latest_heartbeats(db: sqlite3.Connection) -> list[tuple]:
    """Newest beat per node as (node_id, payload, received_at)."""
    rows = db.execute(
        "SELECT h.node_id, h.payload, h.received_at FROM heartbeats h"
        " JOIN (SELECT node_id, MAX(id) AS max_id FROM heartbeats"
        "       GROUP BY node_id) m ON h.id = m.max_id"
        " ORDER BY h.node_id"
    ).fetchall()
    return [(r[0], r[1], r[2]) for r in rows]


def record_attestation(db: sqlite3.Connection, attestation: dict) -> None:
    db.execute(
        "INSERT INTO attestations (ticket_id, event_id, device_pubkey, token,"
        " token_bytes, issued_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (attestation["ticket_id"], attestation["event_id"],
         attestation["device_pubkey"], attestation["token"],
         attestation["token_bytes"], attestation["issued_at"],
         attestation["expires_at"]),
    )
    _enqueue(db, "attestation", attestation)
    db.commit()


def list_tickets(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        "SELECT ticket_id, event_id, buyer_pubkey, issued_at, expires_at"
        " FROM tickets ORDER BY issued_at DESC"
    ).fetchall()
    return [{"ticket_id": r[0], "event_id": r[1], "buyer_pubkey": r[2],
             "issued_at": r[3], "expires_at": r[4]} for r in rows]


def list_attestations(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        "SELECT id, ticket_id, event_id, device_pubkey, token, token_bytes,"
        " issued_at, expires_at FROM attestations ORDER BY issued_at DESC"
    ).fetchall()
    return [{"id": r[0], "ticket_id": r[1], "event_id": r[2],
             "device_pubkey": r[3], "token": r[4], "token_bytes": r[5],
             "issued_at": r[6], "expires_at": r[7]} for r in rows]


def count_rows(db: sqlite3.Connection, table: str) -> int:
    if table not in ("tickets", "attestations", "profiles", "heartbeats"):
        raise ValueError(f"refusing to count unknown table {table}")
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608
