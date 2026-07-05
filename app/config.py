import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    db_path: Path            # SQLite database file
    key_path: Path           # organiser Ed25519 signing key (32-byte seed, hex)
    ticket_ttl_s: int        # ticket validity window from purchase (event duration + buffer)


def get_settings() -> Settings:
    """Read settings from the environment on every call so tests can override
    them per-test without an import-order dance."""
    return Settings(
        db_path=Path(os.environ.get("MESHLINK_DB", "var/meshlink.db")),
        key_path=Path(os.environ.get("MESHLINK_ORGANISER_KEY", "var/organiser_key.hex")),
        ticket_ttl_s=int(os.environ.get("MESHLINK_TICKET_TTL_S", str(24 * 3600))),
    )
