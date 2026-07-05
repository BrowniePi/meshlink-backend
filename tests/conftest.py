import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch) -> TestClient:
    """App client with isolated per-test DB and organiser key."""
    monkeypatch.setenv("MESHLINK_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("MESHLINK_ORGANISER_KEY", str(tmp_path / "organiser_key.hex"))

    from app.main import create_app

    return TestClient(create_app())
