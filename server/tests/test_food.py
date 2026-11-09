import json

import pytest

from app import config
from app.food import llm


@pytest.fixture()
def food_on(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr(config, "TIDB_HOST", "fake")


def fake_item(**kw):
    item = {
        "ref_id": "123", "source": "db", "kind": "food", "name": "Banana", "brand": "",
        "amount": 1, "unit": "g", "amount_g": 118, "estimated_amount": True,
        "base_calories_100g": 89, "base_protein_100g": 1.1, "base_carbs_100g": 22.8,
        "base_fat_100g": 0.3, "base_fiber_100g": 2.6,
    }
    item.update(kw)
    return item


def test_analyze_streams_steps_then_result(client, food_on, monkeypatch):
    def fake_analyze(text, emit):
        emit("🔎", "Cerco «banana»")
        emit("📊", "3 risultati")
        return [fake_item(final_calories=999)]
    monkeypatch.setattr(llm, "analyze_meal", fake_analyze)

    r = client.post("/api/food/analyze", json={"query": "una banana"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in r.text.splitlines()]
    assert [e["type"] for e in events] == ["step", "step", "result"]
    assert events[0]["text"] == "Cerco «banana»"
    assert events[-1]["foods"][0]["name"] == "Banana"


def test_analyze_error_event(client, food_on, monkeypatch):
    def boom(text, emit):
        raise RuntimeError("modello in crisi")
    monkeypatch.setattr(llm, "analyze_meal", boom)
    events = [json.loads(line) for line in client.post("/api/food/analyze", json={"query": "pasta"}).text.splitlines()]
    assert events[-1] == {**events[-1], "type": "error", "detail": "modello in crisi"}


def test_food_requires_token_and_config(client, monkeypatch):
    r = client.post("/api/food/analyze", json={"query": "pasta"})
    assert r.status_code == 503                      # GEMINI/TIDB non configurati
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr(config, "TIDB_HOST", "fake")
    assert client.post("/api/food/analyze", json={"query": "pasta"},
                       headers={"Authorization": "Bearer sbagliato"}).status_code == 401
    assert client.post("/api/meals", json={"items": [fake_item()]},
                       headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/config").json()["food_enabled"] is True


def test_save_meal_recomputes_and_lists(client):
    payload = {
        "eaten_at": "2026-11-07T13:30", "meal_type": "pranzo", "raw_text": "una banana e 6g di creatina",
        "items": [
            fake_item(final_calories=5000),
            fake_item(ref_id="catalog:1", source="catalog", kind="supplement", name="Creatina monoidrato",
                      amount=6, unit="g", amount_g=6, estimated_amount=False,
                      base_calories_100g=0, base_protein_100g=0, base_carbs_100g=0,
                      base_fat_100g=0, base_fiber_100g=None),
        ],
    }
    r = client.post("/api/meals", json=payload)
    assert r.status_code == 200, r.text
    meal = r.json()
    assert meal["eaten_at"] == "2026-11-07T12:30:00Z"   # 13:30 a Roma = 12:30 UTC
    banana = meal["items"][0]
    assert banana["calories"] == pytest.approx(105.02)  # 89 * 118 / 100, non 5000
    assert meal["totals"]["calories"] == pytest.approx(105.0)
    assert meal["items"][1]["kind"] == "supplement" and meal["items"][1]["calories"] == 0

    listed = client.get("/api/meals").json()["meals"]
    assert len(listed) == 1 and len(listed[0]["items"]) == 2
    assert client.get("/api/meals?start=2026-11-08").json()["meals"] == []


def test_daily_totals_and_supplements(client):
    from datetime import datetime
    now = datetime.now(config.LOCAL_TZ).replace(tzinfo=None, microsecond=0).isoformat()
    supp = fake_item(kind="supplement", name="Creatina monoidrato", amount=3, unit="g", amount_g=3,
                     base_calories_100g=0, base_protein_100g=0, base_carbs_100g=0, base_fat_100g=0, base_fiber_100g=0)
    client.post("/api/meals", json={"eaten_at": now, "items": [fake_item(), supp]})
    client.post("/api/meals", json={"eaten_at": now, "items": [supp]})
    days = client.get("/api/meals/daily?days=7").json()["days"]
    assert len(days) == 7
    today = days[-1]
    assert today["meals"] == 2
    assert today["calories"] == pytest.approx(105.0)
    assert today["supplements"] == [{"name": "Creatina monoidrato", "unit": "g", "amount": 6}]
    assert all(d["meals"] == 0 for d in days[:-1])


def test_delete_meal_cascades(client):
    from sqlmodel import Session, select
    from app.db import get_engine
    from app.models import MealItem
    meal_id = client.post("/api/meals", json={"items": [fake_item(), fake_item()]}).json()["id"]
    assert client.delete(f"/api/meals/{meal_id}").status_code == 200
    assert client.delete(f"/api/meals/{meal_id}").status_code == 404
    with Session(get_engine()) as s:
        assert s.exec(select(MealItem)).all() == []


def test_catalog_seed_crud_and_search(client):
    from sqlmodel import Session
    from app.db import get_engine
    from app.food.catalog import search_catalog

    names = [i["name"] for i in client.get("/api/food/catalog").json()["items"]]
    assert "Creatina monoidrato" in names
    with Session(get_engine()) as s:
        assert [r["name"] for r in search_catalog(s, "creatina")] == ["Creatina monoidrato"]
        assert search_catalog(s, "creatina")[0]["id"].startswith("catalog:")
        assert search_catalog(s, "banana") == []

    new = client.post("/api/food/catalog", json={"name": "Whey Isolate", "aliases": "proteine in polvere, whey",
                                                 "kind": "food", "calories_100g": 370, "protein_100g": 90}).json()
    with Session(get_engine()) as s:
        assert search_catalog(s, "whey")[0]["protein_100g"] == 90
    assert client.delete(f"/api/food/catalog/{new['id']}").status_code == 200
    assert client.post("/api/food/catalog", json={"name": "x"}, headers={"Authorization": ""}).status_code == 401


def test_ground_fixes_miscopied_barcode_and_values():
    seen = {"8006862009290": {"id": "8006862009290", "source": "db", "kind": "food", "name": "Cereallegre",
                              "brand": "Bonduelle", "calories_100g": 161.0, "protein_100g": 3.8,
                              "carbs_100g": 21.0, "fat_100g": 6.0, "fiber_100g": None}}
    f = fake_item(ref_id="9079162009290", name="Cereallegre", brand="Bonduelle", amount=200, amount_g=200,
                  base_calories_100g=170)
    assert llm._ground(f, seen) is True
    assert f["ref_id"] == "8006862009290"
    assert f["base_calories_100g"] == 161.0 and f["final_calories"] == 322.0
    assert f["base_fiber_100g"] == 0.0
    assert llm._ground(fake_item(ref_id="nessuno", name="Sconosciuto"), seen) is False


def test_log_meal_compat_shape(client, food_on, monkeypatch):
    monkeypatch.setattr(llm, "analyze_meal", lambda text, emit: [fake_item(final_calories=105, final_protein=1.3,
                                                                           final_carbs=26.9, final_fat=0.4)])
    r = client.post("/api/log_meal", json={"query": "una banana"}, headers={"Authorization": ""})
    assert r.status_code == 200
    f = r.json()["foods"][0]
    assert f["db_id"] == "123" and f["final_calories"] == 105
    assert set(f) == {"db_id", "name", "brand", "amount_g", "base_calories_100g", "base_protein_100g",
                      "base_carbs_100g", "base_fat_100g", "final_calories", "final_protein", "final_carbs", "final_fat"}
