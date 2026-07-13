"""Minimal dual-driver DB access for the user directory.

The directory is the one dataset that lives in two places: a local
node-syncable copy (this backend) and the online master (`MASTER_DB_URL`).
Deployed, both are Postgres (see docker-compose.yml); in dev and tests both
can be SQLite files so nothing needs a server. This wrapper is the smallest
thing that lets the same store/sync code run against either driver — it is
NOT an ORM and must not grow into one.

URL forms: `postgres://` / `postgresql://` → psycopg; anything else is
treated as a SQLite file path (a `sqlite:///` prefix is stripped).
"""
import sqlite3
import threading
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username       TEXT PRIMARY KEY,
    curve25519_pub TEXT NOT NULL,
    ed25519_pub    TEXT NOT NULL,
    created_at     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS friendships (
    user_a       TEXT NOT NULL,
    user_b       TEXT NOT NULL,
    state        TEXT NOT NULL,
    a_shares_loc BOOLEAN NOT NULL,
    b_shares_loc BOOLEAN NOT NULL,
    updated_at   INTEGER NOT NULL,
    PRIMARY KEY (user_a, user_b)
);

-- Account/auth tables. These live on the auth/master DB only and are NEVER
-- synced to nodes (sync copies the `users` table exclusively). `username` is a
-- logical FK to users.username. No location column exists or may ever be added
-- here either — accounts hold credentials, not coordinates.
CREATE TABLE IF NOT EXISTS accounts (
    username       TEXT PRIMARY KEY,
    email          TEXT NOT NULL UNIQUE,
    password_hash  TEXT NOT NULL,
    email_verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at     INTEGER NOT NULL,
    updated_at     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS email_tokens (
    token_hash TEXT PRIMARY KEY,
    username   TEXT NOT NULL,
    purpose    TEXT NOT NULL,   -- 'verify' | 'reset'
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_hash TEXT PRIMARY KEY,
    username   TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    revoked    BOOLEAN NOT NULL DEFAULT FALSE
);

-- Online-mode tables (app/online). friend_requests is the online-primary
-- friend flow (the mesh FRIEND_REQUEST spray remains the offline path).
-- relay_messages and location_blobs hold CIPHERTEXT ONLY: sealed envelopes
-- the server cannot open (E2EE — the backend relays, never reads). Rows are
-- deleted on delivery ack (messages) or overwritten latest-only (location).
CREATE TABLE IF NOT EXISTS friend_requests (
    from_user  TEXT NOT NULL,
    to_user    TEXT NOT NULL,
    state      TEXT NOT NULL,      -- 'pending' | 'accepted' | 'declined'
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (from_user, to_user)
);

CREATE TABLE IF NOT EXISTS relay_messages (
    id         TEXT PRIMARY KEY,
    from_user  TEXT NOT NULL,
    to_user    TEXT NOT NULL,
    ciphertext TEXT NOT NULL,      -- base64 sealed envelope, opaque to server
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS location_blobs (
    owner_user  TEXT NOT NULL,     -- whose location this is
    friend_user TEXT NOT NULL,     -- the one friend this blob is sealed to
    ciphertext  TEXT NOT NULL,     -- sealed latest coordinate, opaque to server
    updated_at  INTEGER NOT NULL,
    PRIMARY KEY (owner_user, friend_user)
);
"""
# Deviations from the spec sketch, deliberate: pubkeys are hex TEXT (matches
# tickets.buyer_pubkey convention and is driver-neutral, vs BYTEA) and
# timestamps are INTEGER Unix seconds (matches every other table here, vs
# TIMESTAMPTZ). No PLAINTEXT location column exists or may ever be added —
# the backend holds identity + social graph in the clear, nothing else.
# Online mode (deliberate relaxation, 2026-07): location_blobs stores the
# latest coordinate as a sealed envelope per (owner, friend) — the server
# stores bytes it cannot open, so "the master DB never sees a coordinate"
# still holds in the readable sense. Guarded by tests/test_online.py.


class Dbx:
    """Thin connection wrapper: `?` placeholders everywhere, translated to
    `%s` for Postgres. Rows come back as plain tuples."""

    def __init__(self, conn, is_postgres: bool, release=None) -> None:
        self._conn = conn
        self._is_postgres = is_postgres
        # Pooled connections go back to the pool instead of being torn down;
        # the pool rolls back anything uncommitted, as closing used to.
        self._release = release

    def execute(self, sql: str, params: tuple = ()):
        if self._is_postgres:
            sql = sql.replace("?", "%s")
            cur = self._conn.cursor()
            cur.execute(sql, params)
            return cur
        return self._conn.execute(sql, params)

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        if self._release is not None:
            self._release(self._conn)
            return
        self._conn.close()

    def __enter__(self) -> "Dbx":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _apply_schema(db: Dbx) -> None:
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)
    db.commit()


_pools: dict[str, object] = {}
_pools_lock = threading.Lock()


def _pool(url: str):
    """The pool for `url`, opened (and its schema asserted) on first use.

    Postgres here is a managed cloud DB, so every connection costs a TLS + auth
    handshake and every statement a full internet round trip — from a dev
    laptop that was ~2.2s and ~0.5s respectively. Opening a connection per
    request and re-running the six `CREATE TABLE IF NOT EXISTS` statements on
    each one put signup at ~7.3s, past the phone's 8s cap on a backend call.
    So: connections outlive the request, and the schema is asserted once per
    pool rather than once per request.
    """
    with _pools_lock:
        pool = _pools.get(url)
        if pool is None:
            from psycopg_pool import ConnectionPool

            pool = ConnectionPool(
                url,
                min_size=1,
                max_size=8,
                # Sync endpoints run in a threadpool, so checkouts are
                # concurrent; validate on checkout so a connection the server
                # dropped while idle surfaces as a retry, not a 500.
                check=ConnectionPool.check_connection,
            )
            pool.wait()
            with pool.connection() as conn:
                _apply_schema(Dbx(conn, is_postgres=True))
            _pools[url] = pool
        return pool


def warm(url: str) -> None:
    """Open the pool ahead of the first request (see [_pool])."""
    _pool(url)


def connect(url: str) -> Dbx:
    """Open a directory DB (creating the schema on first use)."""
    if url.startswith(("postgres://", "postgresql://")):
        pool = _pool(url)
        return Dbx(pool.getconn(), is_postgres=True, release=pool.putconn)
    path = Path(url.removeprefix("sqlite:///"))
    path.parent.mkdir(parents=True, exist_ok=True)
    # SQLite is a local file — connecting is free and each test gets a fresh
    # path, so the schema stays a per-connect assertion here.
    db = Dbx(sqlite3.connect(path), is_postgres=False)
    _apply_schema(db)
    return db
