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
"""
# Deviations from the spec sketch, deliberate: pubkeys are hex TEXT (matches
# tickets.buyer_pubkey convention and is driver-neutral, vs BYTEA) and
# timestamps are INTEGER Unix seconds (matches every other table here, vs
# TIMESTAMPTZ). No location column exists or may ever be added — the backend
# holds identity + social graph only (retention invariant 3 stays a
# node/phone concern; the master DB never sees a coordinate).


class Dbx:
    """Thin connection wrapper: `?` placeholders everywhere, translated to
    `%s` for Postgres. Rows come back as plain tuples."""

    def __init__(self, conn, is_postgres: bool) -> None:
        self._conn = conn
        self._is_postgres = is_postgres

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
        self._conn.close()

    def __enter__(self) -> "Dbx":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def connect(url: str) -> Dbx:
    """Open a directory DB (creating the schema on first use)."""
    if url.startswith(("postgres://", "postgresql://")):
        import psycopg  # deferred: only needed when actually using Postgres

        conn = psycopg.connect(url)
        db = Dbx(conn, is_postgres=True)
    else:
        path = Path(url.removeprefix("sqlite:///"))
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        db = Dbx(conn, is_postgres=False)
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)
    db.commit()
    return db
