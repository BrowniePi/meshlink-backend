"""Pull the live user directory from the online master DB into the local
(node-syncable) copy — the "fetch live user DB" NOC action.

Idempotent by construction: users are upserted keyed on username, so running
it twice changes nothing the second time. Only the users table syncs; the
friendship mirror is written by phones through this backend, and location is
never in either database.
"""
import logging
import time

from .dbx import Dbx, connect

log = logging.getLogger("meshlink.directory.sync")


def sync_from_master(local: Dbx, master_db_url: str) -> dict:
    """Upsert every master user into the local directory. Returns counts the
    NOC button reports: rows added, updated (existing but changed), unchanged."""
    with connect(master_db_url) as master:
        master_users = master.execute(
            "SELECT username, curve25519_pub, ed25519_pub, created_at FROM users",
        ).fetchall()

    local_rows = local.execute(
        "SELECT username, curve25519_pub, ed25519_pub, created_at FROM users",
    ).fetchall()
    local_by_name = {r[0]: (r[1], r[2], r[3]) for r in local_rows}

    added = updated = unchanged = 0
    for username, curve_pub, ed_pub, created_at in master_users:
        current = local_by_name.get(username)
        if current == (curve_pub, ed_pub, created_at):
            unchanged += 1
            continue
        local.execute(
            "INSERT INTO users (username, curve25519_pub, ed25519_pub, created_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT (username) DO UPDATE SET"
            " curve25519_pub = excluded.curve25519_pub,"
            " ed25519_pub = excluded.ed25519_pub,"
            " created_at = excluded.created_at",
            (username, curve_pub, ed_pub, created_at),
        )
        if current is None:
            added += 1
        else:
            updated += 1
    local.commit()

    result = {
        "added": added,
        "updated": updated,
        "unchanged": unchanged,
        "master_total": len(master_users),
        "synced_at": int(time.time()),
    }
    log.info("directory sync from master: %s", result)
    return result
