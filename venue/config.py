import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Repo root, so the .env is found however the server is launched.
_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class VenueSettings:
    supabase_url: str
    anon_key: str
    service_role_key: str
    db_path: str
    jwks_cache: str
    sync_interval_s: int
    # Optional legacy-project HS256 secret; new projects verify via JWKS.
    jwt_secret: str
    # Optional organiser Ed25519 seed (64 hex) for offline ticket/attestation
    # issuance at the venue. Leave unset to 503 those endpoints offline.
    organiser_key_hex: str
    # Shared operator token guarding the NOC portal and its APIs. Unset means
    # the NOC refuses to serve at all — an unauthenticated portal on the venue
    # LAN would expose the ticket and attestation audit logs.
    noc_token: str
    # Heartbeats retained per node in the local mirror. The portal only reads
    # the latest, but a short tail helps when diagnosing a flapping node.
    heartbeat_retain_per_node: int


@lru_cache
def get_settings() -> VenueSettings:
    # Real environment variables win; the .env only fills the gaps.
    load_dotenv(_ENV_FILE, override=False)
    return VenueSettings(
        supabase_url=os.environ.get("VENUE_SUPABASE_URL", "").rstrip("/"),
        anon_key=os.environ.get("VENUE_SUPABASE_ANON_KEY", ""),
        service_role_key=os.environ.get("VENUE_SERVICE_ROLE_KEY", ""),
        db_path=os.environ.get("VENUE_DB", "var/venue.db"),
        jwks_cache=os.environ.get("VENUE_JWKS_CACHE", "var/venue_jwks.json"),
        sync_interval_s=int(os.environ.get("VENUE_SYNC_INTERVAL_S", "30")),
        jwt_secret=os.environ.get("VENUE_SUPABASE_JWT_SECRET", ""),
        organiser_key_hex=os.environ.get("VENUE_ORGANISER_KEY_HEX", ""),
        noc_token=os.environ.get("VENUE_NOC_TOKEN", ""),
        heartbeat_retain_per_node=int(
            os.environ.get("VENUE_HEARTBEAT_RETAIN", "50")),
    )
