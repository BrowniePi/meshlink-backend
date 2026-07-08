import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    db_path: Path            # SQLite database file
    key_path: Path           # organiser Ed25519 signing key (32-byte seed, hex)
    ticket_ttl_s: int        # ticket validity window from purchase (event duration + buffer)
    directory_db_url: str    # user directory DB: postgres:// URL or SQLite path
    master_db_url: str | None  # online master directory (postgres:// URL); None = not configured
    admin_token: str | None  # bearer token guarding /admin/*; None = admin endpoints disabled


def get_settings() -> Settings:
    """Read settings from the environment on every call so tests can override
    them per-test without an import-order dance."""
    db_path = Path(os.environ.get("MESHLINK_DB", "var/meshlink.db"))
    return Settings(
        db_path=db_path,
        key_path=Path(os.environ.get("MESHLINK_ORGANISER_KEY", "var/organiser_key.hex")),
        ticket_ttl_s=int(os.environ.get("MESHLINK_TICKET_TTL_S", str(24 * 3600))),
        # The directory (users + friendship mirror) is the node-syncable copy.
        # Deployed it points at the local Postgres from docker-compose; unset
        # it falls back into the same SQLite file as everything else so dev
        # and tests need no server.
        directory_db_url=os.environ.get("MESHLINK_DATABASE_URL", str(db_path)),
        master_db_url=os.environ.get("MASTER_DB_URL"),
        # TODO(hardening): a static env token is a stopgap — no NOC auth
        # mechanism exists yet. Replace with real operator auth before any
        # internet-reachable deployment.
        admin_token=os.environ.get("MESHLINK_ADMIN_TOKEN"),
    )
