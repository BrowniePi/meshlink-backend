import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    db_path: Path            # SQLite database file
    key_path: Path           # organiser Ed25519 signing key (32-byte seed, hex)
    ticket_ttl_s: int        # ticket validity window from purchase (event duration + buffer)
    directory_db_url: str    # user directory DB: postgres:// URL or SQLite path
    master_db_url: str | None  # online master directory (postgres:// URL); None = not configured
    admin_token: str | None  # bearer token guarding /admin/*; None = admin endpoints disabled
    # Account/auth system. Signups are the account authority and write to the
    # online master DB (falling back to the directory DB in dev/tests); only
    # the public `users` row propagates to nodes via the existing sync.
    auth_db_url: str         # accounts/tokens DB: MASTER_DB_URL if set, else directory DB
    access_token_ttl_s: int  # EdDSA access-token lifetime (short)
    refresh_token_ttl_s: int  # opaque refresh-token lifetime (long)
    email_backend: str       # "console" (dev, logs the link), "resend", or "brevo"
    resend_api_key: str | None  # Resend API key when email_backend == "resend"
    brevo_api_key: str | None  # Brevo API key when email_backend == "brevo"
    email_from: str          # From address on verification/reset emails
    app_base_url: str        # public base URL for verify/reset links in emails
    verification_ttl_s: int  # email-verification token lifetime
    reset_ttl_s: int         # password-reset token lifetime


def get_settings() -> Settings:
    """Read settings from the environment on every call so tests can override
    them per-test without an import-order dance."""
    db_path = Path(os.environ.get("MESHLINK_DB", "var/meshlink.db"))
    directory_db_url = os.environ.get("MESHLINK_DATABASE_URL", str(db_path))
    master_db_url = os.environ.get("MASTER_DB_URL")
    return Settings(
        db_path=db_path,
        key_path=Path(os.environ.get("MESHLINK_ORGANISER_KEY", "var/organiser_key.hex")),
        ticket_ttl_s=int(os.environ.get("MESHLINK_TICKET_TTL_S", str(24 * 3600))),
        # The directory (users + friendship mirror) is the node-syncable copy.
        # Deployed it points at the local Postgres from docker-compose; unset
        # it falls back into the same SQLite file as everything else so dev
        # and tests need no server.
        directory_db_url=directory_db_url,
        master_db_url=master_db_url,
        # TODO(hardening): a static env token is a stopgap — no NOC auth
        # mechanism exists yet. Replace with real operator auth before any
        # internet-reachable deployment.
        admin_token=os.environ.get("MESHLINK_ADMIN_TOKEN"),
        # Auth targets the online master DB (that's where accounts live and
        # where signups propagate to nodes from); with no master configured it
        # falls back to the directory DB so dev/tests need no separate server.
        auth_db_url=master_db_url or directory_db_url,
        access_token_ttl_s=int(os.environ.get("MESHLINK_ACCESS_TTL_S", "900")),
        refresh_token_ttl_s=int(os.environ.get("MESHLINK_REFRESH_TTL_S", str(30 * 24 * 3600))),
        email_backend=os.environ.get("MESHLINK_EMAIL_BACKEND", "console"),
        resend_api_key=os.environ.get("MESHLINK_RESEND_API_KEY"),
        brevo_api_key=os.environ.get("MESHLINK_BREVO_API_KEY"),
        email_from=os.environ.get("MESHLINK_EMAIL_FROM", "noreply@meshlink.dev"),
        app_base_url=os.environ.get("MESHLINK_APP_BASE_URL", "http://localhost:8000"),
        verification_ttl_s=int(os.environ.get("MESHLINK_VERIFY_TTL_S", str(24 * 3600))),
        reset_ttl_s=int(os.environ.get("MESHLINK_RESET_TTL_S", "3600")),
    )
