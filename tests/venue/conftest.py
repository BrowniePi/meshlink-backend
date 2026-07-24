import sqlite3

import pytest

from venue import config
from venue import db as venue_db


@pytest.fixture
def venue_env(tmp_path, monkeypatch):
    """Point venue settings at a temp dir and reset the settings cache."""
    monkeypatch.setenv("VENUE_SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setenv("VENUE_SUPABASE_ANON_KEY", "anon-key")
    monkeypatch.setenv("VENUE_SERVICE_ROLE_KEY", "service-key")
    monkeypatch.setenv("VENUE_DB", str(tmp_path / "venue.db"))
    monkeypatch.setenv("VENUE_JWKS_CACHE", str(tmp_path / "jwks.json"))
    monkeypatch.setenv("VENUE_SUPABASE_JWT_SECRET", "test-hs256-secret")
    monkeypatch.setenv("VENUE_ORGANISER_KEY_HEX", "11" * 32)
    monkeypatch.setenv("VENUE_NOC_TOKEN", "noc-test-token")
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


@pytest.fixture
def db(venue_env) -> sqlite3.Connection:
    conn = venue_db.connect(":memory:")
    yield conn
    conn.close()
