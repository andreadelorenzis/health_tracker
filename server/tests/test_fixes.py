"""Short sessions hidden and dashboard without token from the private network."""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import config

from .factories import make_run
from .test_food import fake_item


def test_short_sessions_are_hidden_but_kept(client):
    start = datetime(2026, 11, 3, 7, 0, tzinfo=timezone.utc)
    # real 5 km + a session cancelled after 20 seconds
    client.post("/api/ingest/runs", json={"runs": [
        make_run("ok"),
        make_run("short", start=start, km=0.05, pace_s=400),
    ]})
    assert len(client.get("/api/activities").json()["activities"]) == 1
    assert len(client.get("/api/activities?include_short=true").json()["activities"]) == 2
    assert client.get("/api/runs").json()["total"] == 1
    assert client.get("/api/runs?include_short=true").json()["total"] == 2
    assert client.get("/api/stats/summary").json()["all_time"]["runs"] == 1
    assert [t["count"] for t in client.get("/api/activities/types").json()["types"]] == [1]
    assert len(client.get("/api/stats/trend").json()) == 1


def test_short_filter_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(config, "MIN_ACTIVITY_S", 0)
    client.post("/api/ingest/runs", json={"runs": [make_run("short", km=0.05, pace_s=400)]})
    assert len(client.get("/api/activities").json()["activities"]) == 1


@pytest.fixture()
def anon(client):
    """Client without token, with the address chosen by the test."""
    from app.main import app

    def make(host):
        return TestClient(app, client=(host, 50000))
    return make


def test_dashboard_no_token_only_from_private_network(client, anon, monkeypatch):
    meal = {"items": [fake_item()]}
    lan, internet = anon("192.168.1.20"), anon("8.8.8.8")

    # without the flag the token is always needed
    assert lan.post("/api/meals", json=meal).status_code == 401
    assert lan.get("/api/config").json()["token_required"] is True

    monkeypatch.setattr(config, "DASHBOARD_NO_TOKEN", True)
    assert lan.get("/api/config").json()["token_required"] is False
    assert lan.post("/api/meals", json=meal).status_code == 200
    assert lan.get("/api/agent/models").status_code == 200
    assert anon("127.0.0.1").post("/api/meals", json=meal).status_code == 200

    # from outside it stays mandatory
    assert internet.get("/api/config").json()["token_required"] is True
    assert internet.post("/api/meals", json=meal).status_code == 401

    # sync and import ask for it anyway, even from the LAN
    assert lan.post("/api/ingest/runs", json={"runs": []}).status_code == 401
    assert lan.get("/api/ingest/last-sync").status_code == 401
