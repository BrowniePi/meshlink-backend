import sqlite3

from .config import get_settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id    TEXT PRIMARY KEY,
    event_id     TEXT NOT NULL,
    buyer_pubkey TEXT NOT NULL,
    issued_at    INTEGER NOT NULL,
    expires_at   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS heartbeats (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id               TEXT NOT NULL,
    uptime_s              INTEGER NOT NULL,
    connected_phone_count INTEGER NOT NULL,
    zone_id               INTEGER NOT NULL,
    batman_peer_count     INTEGER NOT NULL,
    received_at           INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_heartbeats_node_time
    ON heartbeats (node_id, received_at DESC);
"""


def connect() -> sqlite3.Connection:
    """Open a connection to the configured database, creating the schema on
    first use. Callers are responsible for closing (use `with closing(...)`)."""
    path = get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn
