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
    phone_telemetry       TEXT,
    received_at           INTEGER NOT NULL,
    zone_name             TEXT,
    sent_at               TEXT,
    ble_count             INTEGER,
    wifi_count            INTEGER,
    battery_percent       INTEGER,
    battery_charging      INTEGER,
    battery_source        TEXT,
    relay_json            TEXT,
    platform              TEXT,
    cpu_temp_c            REAL,
    load_avg_1m           REAL,
    mem_used_percent      REAL,
    disk_used_percent     REAL
);
CREATE INDEX IF NOT EXISTS idx_heartbeats_node_time
    ON heartbeats (node_id, received_at DESC);

CREATE TABLE IF NOT EXISTS attestations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id     TEXT NOT NULL,
    event_id      TEXT NOT NULL,
    device_pubkey TEXT NOT NULL,
    token         TEXT NOT NULL,
    token_bytes   INTEGER NOT NULL,
    issued_at     INTEGER NOT NULL,
    expires_at    INTEGER NOT NULL
);
"""

# Additive columns for databases created before the column existed. Each runs
# once and then fails with "duplicate column name" forever after — ignored.
_MIGRATIONS = [
    "ALTER TABLE heartbeats ADD COLUMN phone_telemetry TEXT",  # Phase 7
    "ALTER TABLE heartbeats ADD COLUMN zone_name TEXT",  # Phase 7 v2 payload
    "ALTER TABLE heartbeats ADD COLUMN sent_at TEXT",
    "ALTER TABLE heartbeats ADD COLUMN ble_count INTEGER",
    "ALTER TABLE heartbeats ADD COLUMN wifi_count INTEGER",
    "ALTER TABLE heartbeats ADD COLUMN battery_percent INTEGER",
    "ALTER TABLE heartbeats ADD COLUMN battery_charging INTEGER",
    "ALTER TABLE heartbeats ADD COLUMN battery_source TEXT",
    "ALTER TABLE heartbeats ADD COLUMN relay_json TEXT",
    "ALTER TABLE heartbeats ADD COLUMN platform TEXT",
    "ALTER TABLE heartbeats ADD COLUMN cpu_temp_c REAL",
    "ALTER TABLE heartbeats ADD COLUMN load_avg_1m REAL",
    "ALTER TABLE heartbeats ADD COLUMN mem_used_percent REAL",
    "ALTER TABLE heartbeats ADD COLUMN disk_used_percent REAL",
]


def connect() -> sqlite3.Connection:
    """Open a connection to the configured database, creating the schema on
    first use. Callers are responsible for closing (use `with closing(...)`)."""
    path = get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    for migration in _MIGRATIONS:
        try:
            conn.execute(migration)
        except sqlite3.OperationalError:
            pass  # column already there (fresh schema or migrated earlier)
    return conn
