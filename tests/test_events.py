"""GET /events — the env-seeded catalogue the app's event picker reads."""


def test_default_event_list(client):
    resp = client.get("/events")
    assert resp.status_code == 200
    assert resp.json() == {
        "events": [{"event_id": "meshlink-demo", "name": "MeshLink Demo"}]
    }


def test_env_seeded_events(client, monkeypatch):
    monkeypatch.setenv(
        "MESHLINK_EVENTS",
        "summerfest-2026=Summerfest 2026, techfair, bare-id = Spaced Name ,",
    )
    resp = client.get("/events")
    assert resp.status_code == 200
    assert resp.json()["events"] == [
        {"event_id": "summerfest-2026", "name": "Summerfest 2026"},
        {"event_id": "techfair", "name": "techfair"},  # bare id names itself
        {"event_id": "bare-id", "name": "Spaced Name"},
    ]
