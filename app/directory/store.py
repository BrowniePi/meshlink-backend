"""User directory + friendship mirror storage.

The backend holds identity and social graph ONLY. No location is ever stored
here or in the master DB — location lives on phones and (latest coordinate
only) on nodes. The friendship mirror exists for directory/recovery; the
phones remain the source of truth for consent state.
"""
import time

from ..config import get_settings
from .dbx import Dbx, connect

USERNAME_MAX = 32  # matches meshlink-core friends/wire.py MAX_USERNAME_BYTES


class DuplicateUsername(Exception):
    pass


def connect_local() -> Dbx:
    return connect(get_settings().directory_db_url)


def create_user(db: Dbx, username: str, curve25519_pub: str, ed25519_pub: str,
                created_at: int | None = None) -> dict:
    if created_at is None:
        created_at = int(time.time())
    existing = db.execute(
        "SELECT username FROM users WHERE username = ?", (username,)
    ).fetchone()
    if existing:
        raise DuplicateUsername(username)
    db.execute(
        "INSERT INTO users (username, curve25519_pub, ed25519_pub, created_at)"
        " VALUES (?, ?, ?, ?)",
        (username, curve25519_pub, ed25519_pub, created_at),
    )
    db.commit()
    return {
        "username": username,
        "curve25519_pub": curve25519_pub,
        "ed25519_pub": ed25519_pub,
        "created_at": created_at,
    }


def delete_user(db: Dbx, username: str) -> None:
    db.execute("DELETE FROM users WHERE username = ?", (username,))
    db.commit()


def get_user(db: Dbx, username: str) -> dict | None:
    row = db.execute(
        "SELECT username, curve25519_pub, ed25519_pub, created_at"
        " FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    if row is None:
        return None
    return {
        "username": row[0],
        "curve25519_pub": row[1],
        "ed25519_pub": row[2],
        "created_at": row[3],
    }


def list_users(db: Dbx) -> list[dict]:
    rows = db.execute(
        "SELECT username, curve25519_pub, ed25519_pub, created_at"
        " FROM users ORDER BY username",
    ).fetchall()
    return [
        {"username": r[0], "curve25519_pub": r[1], "ed25519_pub": r[2],
         "created_at": r[3]}
        for r in rows
    ]


def canonical_pair(user_a: str, user_b: str, a_shares: bool, b_shares: bool):
    """Friendships store one row per pair in lexicographic order; the share
    flags travel with their user when the pair is flipped."""
    if user_a <= user_b:
        return user_a, user_b, a_shares, b_shares
    return user_b, user_a, b_shares, a_shares


def upsert_friendship(db: Dbx, user_a: str, user_b: str, state: str,
                      a_shares_loc: bool, b_shares_loc: bool,
                      updated_at: int | None = None) -> dict:
    if updated_at is None:
        updated_at = int(time.time())
    a, b, a_shares, b_shares = canonical_pair(user_a, user_b,
                                              a_shares_loc, b_shares_loc)
    db.execute(
        "INSERT INTO friendships (user_a, user_b, state, a_shares_loc,"
        " b_shares_loc, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (user_a, user_b) DO UPDATE SET"
        " state = excluded.state, a_shares_loc = excluded.a_shares_loc,"
        " b_shares_loc = excluded.b_shares_loc, updated_at = excluded.updated_at",
        (a, b, state, a_shares, b_shares, updated_at),
    )
    db.commit()
    return {"user_a": a, "user_b": b, "state": state,
            "a_shares_loc": a_shares, "b_shares_loc": b_shares,
            "updated_at": updated_at}


def friendships_of(db: Dbx, username: str) -> list[dict]:
    rows = db.execute(
        "SELECT user_a, user_b, state, a_shares_loc, b_shares_loc, updated_at"
        " FROM friendships WHERE user_a = ? OR user_b = ?"
        " ORDER BY user_a, user_b",
        (username, username),
    ).fetchall()
    return [
        {"user_a": r[0], "user_b": r[1], "state": r[2],
         "a_shares_loc": bool(r[3]), "b_shares_loc": bool(r[4]),
         "updated_at": r[5]}
        for r in rows
    ]
