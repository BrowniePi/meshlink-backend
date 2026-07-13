"""Online-mode storage: friend requests, E2EE message relay, location blobs.

Everything here is account-scoped (bearer auth at the router). The server
never sees plaintext message text or coordinates — relay_messages and
location_blobs hold sealed envelopes only. Friend requests are the
online-primary path for making friends; the mesh FRIEND_REQUEST spray stays
as the offline fallback and both converge on the same phone-side state
machine.
"""
import secrets
import time

from ..directory.dbx import Dbx

PENDING = "pending"
ACCEPTED = "accepted"
DECLINED = "declined"


# --- friend requests -------------------------------------------------------

def create_request(db: Dbx, from_user: str, to_user: str,
                   now: int | None = None) -> dict:
    """Create (or revive a declined) pending request. Idempotent while
    pending: re-sending returns the existing row's timestamps."""
    if now is None:
        now = int(time.time())
    row = db.execute(
        "SELECT state, created_at FROM friend_requests"
        " WHERE from_user = ? AND to_user = ?",
        (from_user, to_user),
    ).fetchone()
    if row and row[0] == PENDING:
        return {"from_user": from_user, "to_user": to_user, "state": PENDING,
                "created_at": row[1]}
    db.execute(
        "INSERT INTO friend_requests (from_user, to_user, state, created_at,"
        " updated_at) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (from_user, to_user) DO UPDATE SET"
        " state = excluded.state, created_at = excluded.created_at,"
        " updated_at = excluded.updated_at",
        (from_user, to_user, PENDING, now, now),
    )
    db.commit()
    return {"from_user": from_user, "to_user": to_user, "state": PENDING,
            "created_at": now}


def pending_requests(db: Dbx, username: str) -> dict:
    """Pending requests involving `username`, split incoming/outgoing."""
    incoming = db.execute(
        "SELECT from_user, created_at FROM friend_requests"
        " WHERE to_user = ? AND state = ? ORDER BY created_at",
        (username, PENDING),
    ).fetchall()
    outgoing = db.execute(
        "SELECT to_user, created_at FROM friend_requests"
        " WHERE from_user = ? AND state = ? ORDER BY created_at",
        (username, PENDING),
    ).fetchall()
    return {
        "incoming": [{"from_user": r[0], "created_at": r[1]} for r in incoming],
        "outgoing": [{"to_user": r[0], "created_at": r[1]} for r in outgoing],
    }


def resolve_request(db: Dbx, from_user: str, to_user: str, state: str,
                    now: int | None = None) -> bool:
    """Move a pending request to accepted/declined. False if none pending."""
    if now is None:
        now = int(time.time())
    cur = db.execute(
        "UPDATE friend_requests SET state = ?, updated_at = ?"
        " WHERE from_user = ? AND to_user = ? AND state = ?",
        (state, now, from_user, to_user, PENDING),
    )
    db.commit()
    return cur.rowcount == 1


def friendship_state(db: Dbx, user_a: str, user_b: str) -> str | None:
    """State of the canonical friendship row for the pair, or None."""
    a, b = (user_a, user_b) if user_a <= user_b else (user_b, user_a)
    row = db.execute(
        "SELECT state FROM friendships WHERE user_a = ? AND user_b = ?",
        (a, b),
    ).fetchone()
    return row[0] if row else None


# --- E2EE message relay ----------------------------------------------------

def put_message(db: Dbx, from_user: str, to_user: str, ciphertext: str,
                now: int | None = None) -> dict:
    if now is None:
        now = int(time.time())
    msg_id = secrets.token_hex(16)
    db.execute(
        "INSERT INTO relay_messages (id, from_user, to_user, ciphertext,"
        " created_at) VALUES (?, ?, ?, ?, ?)",
        (msg_id, from_user, to_user, ciphertext, now),
    )
    db.commit()
    return {"id": msg_id, "from_user": from_user, "to_user": to_user,
            "ciphertext": ciphertext, "created_at": now}


def inbox(db: Dbx, username: str) -> list[dict]:
    """Undelivered messages for `username` (delivery = explicit ack)."""
    rows = db.execute(
        "SELECT id, from_user, ciphertext, created_at FROM relay_messages"
        " WHERE to_user = ? ORDER BY created_at, id",
        (username,),
    ).fetchall()
    return [{"id": r[0], "from_user": r[1], "ciphertext": r[2],
             "created_at": r[3]} for r in rows]


def ack_messages(db: Dbx, username: str, ids: list[str]) -> int:
    """Delete acked messages addressed to `username`. Returns rows removed."""
    removed = 0
    for msg_id in ids:
        cur = db.execute(
            "DELETE FROM relay_messages WHERE id = ? AND to_user = ?",
            (msg_id, username),
        )
        removed += cur.rowcount
    db.commit()
    return removed


# --- sealed location blobs -------------------------------------------------

def put_location_blobs(db: Dbx, owner: str, blobs: list[dict],
                       now: int | None = None) -> int:
    """Replace ALL of `owner`'s blobs with the given set (latest-only, and
    absence == not shared, so revoking a friend is just re-uploading without
    them)."""
    if now is None:
        now = int(time.time())
    db.execute("DELETE FROM location_blobs WHERE owner_user = ?", (owner,))
    for blob in blobs:
        db.execute(
            "INSERT INTO location_blobs (owner_user, friend_user, ciphertext,"
            " updated_at) VALUES (?, ?, ?, ?)",
            (owner, blob["friend_username"], blob["ciphertext"], now),
        )
    db.commit()
    return len(blobs)


def get_location_blob(db: Dbx, owner: str, friend: str) -> dict | None:
    row = db.execute(
        "SELECT ciphertext, updated_at FROM location_blobs"
        " WHERE owner_user = ? AND friend_user = ?",
        (owner, friend),
    ).fetchone()
    if row is None:
        return None
    return {"ciphertext": row[0], "updated_at": row[1]}
