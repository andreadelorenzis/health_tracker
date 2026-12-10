"""Nutrition read from LibreMeal: the libremeal_* tools, on only with LIBREMEAL_URL and never on the MCP."""
import httpx
import pytest
from sqlmodel import Session

from app import config
from app.agent.tools import TOOLS, allowed
from app.db import get_engine
from app.errors import Unavailable

MEAL = {"id": 7, "eaten_at": "2026-12-10T12:00:00Z", "local_time": "2026-12-10T13:00:00+01:00", "meal_type": "pranzo",
        "raw_text": "pasta", "items": [{"name": "Pasta", "brand": "Barilla", "amount": 80, "unit": "g", "amount_g": 80,
                                         "calories": 286, "protein": 10, "carbs": 57, "fat": 1.6, "fiber": 2.4,
                                         "base_calories_100g": 358, "ref_id": "123", "kind": "food"}]}


@pytest.fixture
def libremeal(monkeypatch):
    seen = []

    def fake_get(url, params=None, headers=None, timeout=None):
        seen.append((url, params, headers))
        if url.endswith("/api/meals"):
            return httpx.Response(200, json={"meals": [MEAL]})
        return httpx.Response(200, json={"targets": {"calories": 2000}, "days": []})
    monkeypatch.setattr(config, "LIBREMEAL_URL", "http://lm:8080")
    monkeypatch.setattr(config, "LIBREMEAL_TOKEN", "secret")
    monkeypatch.setattr(httpx, "get", fake_get)
    return seen


def run(name, args=None):
    t = TOOLS[name]
    with Session(get_engine()) as s:
        return t.fn(s, t.validate(args or {}))


def test_tools_only_with_url(client, monkeypatch):
    monkeypatch.setattr(config, "LIBREMEAL_URL", "")
    assert not any(t.name.startswith("libremeal_") for t in allowed())
    monkeypatch.setattr(config, "LIBREMEAL_URL", "http://lm:8080")
    assert {"libremeal_nutrition", "libremeal_meals"} <= {t.name for t in allowed()}
    from app import mcp_server
    assert not any(t.name.startswith("libremeal_") for t in mcp_server.read_tools())


def test_meals_are_compact_and_token_is_sent(client, libremeal):
    out = run("libremeal_meals", {"start": "2026-12-10"})
    item = out["meals"][0]["items"][0]
    assert item["name"] == "Pasta" and item["calories"] == 286 and "base_calories_100g" not in item
    url, params, headers = libremeal[0]
    assert url == "http://lm:8080/api/meals" and params["start"] == params["end"] == "2026-12-10"
    assert headers == {"Authorization": "Bearer secret"}
    assert run("libremeal_nutrition", {"days": 3})["targets"]["calories"] == 2000
    assert libremeal[1][1] == {"days": 3}


def test_unreachable_is_a_clear_error(client, monkeypatch):
    monkeypatch.setattr(config, "LIBREMEAL_URL", "http://lm:8080")

    def down(*_a, **_k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "get", down)
    with pytest.raises(Unavailable, match="non raggiungibile"):
        run("libremeal_nutrition")
