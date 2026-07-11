import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch) -> TestClient:
    """App client with isolated per-test DB and organiser key."""
    monkeypatch.setenv("MESHLINK_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("MESHLINK_ORGANISER_KEY", str(tmp_path / "organiser_key.hex"))
    # Directory/accounts live on MASTER_DB_URL / MESHLINK_DATABASE_URL when
    # set (e.g. from a developer's .env) — without overriding them here,
    # tests would hit that live database instead of a per-test SQLite file.
    # Set (not delenv) MASTER_DB_URL to "" — app.config calls load_dotenv() on
    # import, which backfills any *absent* var from .env; an empty string
    # counts as "present" so it survives and falls back to directory_db_url.
    monkeypatch.setenv("MESHLINK_DATABASE_URL", str(tmp_path / "test-directory.db"))
    monkeypatch.setenv("MASTER_DB_URL", "")

    from app.main import create_app

    return TestClient(create_app())
