"""Uplink probe, outbox replay, and pull-down sync against Supabase.

Replay happens FIFO with the service-role key as direct PostgREST table
writes (the venue already enforced the domain rules when it accepted the
write). 4xx responses mean the op can never succeed (e.g. the row was acked
elsewhere first) — the op is dropped and logged. Network errors and 5xx stop
the round; the op stays queued.

Pull-down replaces the local mirrors wholesale AFTER a fully successful
replay, so local unsynced writes are never overwritten: by the time we pull,
they are already on the server.

Conflict semantics are those of the domain: messages are append-only with
ack=delete, location blobs are latest-wins per owner (queued replace-alls are
coalesced in domain.put_location_blobs), and friend-request resolves only
ever move pending -> accepted/declined.
"""
import json
import logging
import sqlite3
import threading
import time

import httpx

from . import auth
from .config import get_settings

logger = logging.getLogger(__name__)


class UplinkDown(Exception):
    """Raised when an operator-triggered sync needs the uplink and it is gone."""

_PULL_TABLES = {
    "profiles": "username, curve25519_pub, ed25519_pub, created_at",
    "friendships": "user_a, user_b, state, a_shares_loc, b_shares_loc, updated_at",
    "friend_requests": "from_user, to_user, state, created_at, updated_at",
    "relay_messages": "id, from_user, to_user, ciphertext, created_at",
    "events": "event_id, name",
    "tickets": "ticket_id, event_id, buyer_pubkey, issued_at, expires_at",
    "attestations": ("id, ticket_id, event_id, device_pubkey, token,"
                     " token_bytes, issued_at, expires_at"),
}

# Heartbeats are deliberately absent: nodes beat at the venue, so the local
# rows are the authoritative copy and a wholesale pull would erase them.


class SyncWorker:
    """Owns the online/offline flag the API server consults."""

    def __init__(self, db: sqlite3.Connection, client: httpx.Client | None = None):
        self.settings = get_settings()
        self.db = db
        self.db_lock = threading.Lock()
        self.client = client or httpx.Client(timeout=10)
        self.online = False
        self._stop = threading.Event()

    # --- uplink --------------------------------------------------------------

    def _service_headers(self) -> dict:
        key = self.settings.service_role_key
        return {"apikey": key, "Authorization": f"Bearer {key}"}

    def probe(self) -> bool:
        try:
            resp = self.client.get(
                f"{self.settings.supabase_url}/auth/v1/health",
                headers={"apikey": self.settings.anon_key}, timeout=5)
            self.online = resp.status_code == 200
        except httpx.HTTPError:
            self.online = False
        return self.online

    # --- outbox replay ---------------------------------------------------------

    def _rest(self, method: str, path: str, *, params: dict | None = None,
              body=None, prefer: str | None = None) -> httpx.Response:
        headers = self._service_headers()
        if prefer:
            headers["Prefer"] = prefer
        return self.client.request(
            method, f"{self.settings.supabase_url}{path}",
            params=params, json=body, headers=headers)

    def _replay_op(self, op: str, payload: dict) -> httpx.Response:
        if op == "send_message":
            return self._rest("POST", "/rest/v1/relay_messages", body=payload,
                              prefer="resolution=ignore-duplicates,return=minimal")
        if op == "ack_messages":
            ids = ",".join(f'"{i}"' for i in payload["ids"])
            return self._rest("DELETE", "/rest/v1/relay_messages", params={
                "id": f"in.({ids})", "to_user": f"eq.{payload['to_user']}"})
        if op == "friend_request":
            return self._rest("POST", "/rest/v1/friend_requests", body={
                "from_user": payload["from_user"], "to_user": payload["to_user"],
                "state": "pending", "created_at": payload["created_at"],
                "updated_at": payload["created_at"],
            }, prefer="resolution=merge-duplicates,return=minimal")
        if op == "resolve_request":
            return self._rest("PATCH", "/rest/v1/friend_requests", params={
                "from_user": f"eq.{payload['from_user']}",
                "to_user": f"eq.{payload['to_user']}",
                "state": "eq.pending",
            }, body={"state": payload["state"],
                     "updated_at": payload["updated_at"]},
                prefer="return=minimal")
        if op == "upsert_friendship":
            return self._rest("POST", "/rest/v1/friendships", body=payload,
                              prefer="resolution=merge-duplicates,return=minimal")
        if op == "put_location":
            resp = self._rest("DELETE", "/rest/v1/location_blobs", params={
                "owner_user": f"eq.{payload['owner']}"})
            if resp.status_code >= 300:
                return resp
            rows = [{"owner_user": payload["owner"],
                     "friend_user": b["friend_username"],
                     "ciphertext": b["ciphertext"],
                     "updated_at": payload["updated_at"]}
                    for b in payload["blobs"]]
            if not rows:
                return resp
            return self._rest("POST", "/rest/v1/location_blobs", body=rows,
                              prefer="resolution=merge-duplicates,return=minimal")
        if op == "ticket":
            return self._rest("POST", "/rest/v1/tickets", body=payload,
                              prefer="resolution=ignore-duplicates,return=minimal")
        if op == "attestation":
            # id is cloud-assigned; sending the local rowid would collide.
            return self._rest("POST", "/rest/v1/attestations", body={
                k: v for k, v in payload.items() if k != "id"
            }, prefer="resolution=ignore-duplicates,return=minimal")
        if op == "heartbeat":
            return self._rest("POST", "/rest/v1/heartbeats", body={
                "node_id": payload["node_id"], "payload": payload["payload"],
            }, prefer="return=minimal")
        raise ValueError(f"unknown outbox op {op}")

    def replay_outbox(self) -> bool:
        """Replay FIFO. Returns True when the outbox is fully drained."""
        while True:
            with self.db_lock:
                row = self.db.execute(
                    "SELECT seq, op, payload FROM outbox ORDER BY seq LIMIT 1"
                ).fetchone()
            if row is None:
                return True
            seq, op, payload = row[0], row[1], json.loads(row[2])
            try:
                resp = self._replay_op(op, payload)
            except httpx.HTTPError as exc:
                logger.warning("outbox replay paused (network): %s", exc)
                return False
            if resp.status_code >= 500:
                logger.warning("outbox replay paused (server %s): %s",
                               resp.status_code, resp.text[:200])
                return False
            if resp.status_code >= 400:
                logger.error("dropping outbox op %s seq=%s: %s %s",
                             op, seq, resp.status_code, resp.text[:200])
            with self.db_lock:
                self.db.execute("DELETE FROM outbox WHERE seq = ?", (seq,))
                self.db.commit()

    # --- pull-down -------------------------------------------------------------

    def pull_down(self) -> None:
        for table, columns in _PULL_TABLES.items():
            resp = self._rest("GET", f"/rest/v1/{table}",
                              params={"select": columns})
            resp.raise_for_status()
            rows = resp.json()
            cols = [c.strip() for c in columns.split(",")]
            placeholders = ", ".join("?" for _ in cols)
            with self.db_lock:
                self.db.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names
                self.db.executemany(
                    f"INSERT INTO {table} ({', '.join(cols)})"  # noqa: S608
                    f" VALUES ({placeholders})",
                    [tuple(int(r[c]) if isinstance(r[c], bool) else r[c]
                           for c in cols) for r in rows],
                )
                self.db.commit()

    # --- operator-triggered directory sync ---------------------------------------

    def sync_profiles(self) -> dict:
        """Pull the live user directory into the local node-syncable copy.

        The NOC's "fetch live user DB" button. Distinct from pull_down's
        wholesale replace in two ways that matter to an operator: it upserts
        rather than delete-then-insert, so the directory is never momentarily
        empty while phones are reading it, and it reports what actually
        changed. Idempotent — running it twice changes nothing the second time.
        """
        if not self.online and not self.probe():
            raise UplinkDown("venue has no uplink to the master directory")
        resp = self._rest("GET", "/rest/v1/profiles",
                          params={"select": _PULL_TABLES["profiles"]})
        resp.raise_for_status()
        master = resp.json()

        with self.db_lock:
            local = {r[0]: (r[1], r[2], r[3]) for r in self.db.execute(
                "SELECT username, curve25519_pub, ed25519_pub, created_at"
                " FROM profiles").fetchall()}
            added = updated = unchanged = 0
            for row in master:
                key = (row["curve25519_pub"], row["ed25519_pub"],
                       row["created_at"])
                current = local.get(row["username"])
                if current == key:
                    unchanged += 1
                    continue
                self.db.execute(
                    "INSERT INTO profiles (username, curve25519_pub,"
                    " ed25519_pub, created_at) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT (username) DO UPDATE SET"
                    " curve25519_pub = excluded.curve25519_pub,"
                    " ed25519_pub = excluded.ed25519_pub,"
                    " created_at = excluded.created_at",
                    (row["username"], *key),
                )
                if current is None:
                    added += 1
                else:
                    updated += 1
            self.db.commit()

        result = {"added": added, "updated": updated, "unchanged": unchanged,
                  "master_total": len(master), "synced_at": int(time.time())}
        logger.info("directory sync from master: %s", result)
        return result

    # --- loop ------------------------------------------------------------------

    def run_once(self) -> None:
        if not self.probe():
            return
        try:
            auth.refresh_jwks(self.client)
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("JWKS refresh failed: %s", exc)
        try:
            if self.replay_outbox():
                self.pull_down()
        except httpx.HTTPError as exc:
            logger.warning("sync round failed: %s", exc)
            self.online = self.probe()

    def run_forever(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(self.settings.sync_interval_s)

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self.run_forever, daemon=True,
                                  name="venue-sync")
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()
