"""Nutrition analysis: trend, summary, most frequent, supplements."""
from datetime import datetime, timedelta

import pytest

from app import config

from .test_food import fake_item


def at(days_ago, hour=13):
    d = datetime.now(config.LOCAL_TZ).replace(tzinfo=None, hour=hour, minute=0, second=0, microsecond=0)
    return (d - timedelta(days=days_ago)).isoformat()


def meal(client, days_ago, meal_type="pranzo", items=None, hour=13):
    r = client.post("/api/meals", json={"eaten_at": at(days_ago, hour), "meal_type": meal_type,
                                        "items": items or [fake_item()]})
    assert r.status_code == 200, r.text
    return r.json()


def pasta(grams=100):
    return fake_item(name="Pasta", amount=grams, unit="g", amount_g=grams, estimated_amount=False,
                     base_calories_100g=350, base_protein_100g=12, base_carbs_100g=70, base_fat_100g=1.5, base_fiber_100g=3)


def test_summary_compares_with_goal_and_previous_days(client):
    client.put("/api/food/goals", json={"calories": 1000})
    meal(client, 1, items=[pasta(200)])                  # 700 kcal yesterday
    meal(client, 2, items=[pasta(100)])                  # 350 kcal the day before yesterday
    meal(client, 9, items=[pasta(100)])                  # previous week: 350
    s = client.get("/api/food/stats/summary?period=week").json()
    kcal = next(r for r in s["rows"] if r["key"] == "calories")
    assert s["logged_days"] == 2 and s["previous_logged_days"] == 1
    assert kcal["avg"] == 525 and kcal["previous"] == 350 and kcal["delta_pct"] == 50 and kcal["target_pct"] == 52


def test_trends_average_logged_days_and_meal_types(client):
    meal(client, 0, "colazione", [fake_item()], hour=8)
    meal(client, 0, "cena", [pasta(100)], hour=20)
    t = client.get("/api/food/stats/trends?period=week&n=4").json()
    assert len(t["periods"]) == 4
    cur = t["periods"][-1]
    assert cur["logged_days"] == 1 and cur["calories"] == pytest.approx(455, abs=0.1)
    assert cur["by_type"]["cena"] == 350 and cur["by_type"]["colazione"] == 105 and cur["by_type"]["pranzo"] == 0
    assert all(p["calories"] is None for p in t["periods"][:-1] if not p["logged_days"])
    assert client.get("/api/food/stats/trends?period=month&n=3").json()["periods"][-1]["logged_days"] >= 1


def test_top_foods_and_meals(client):
    for d in (1, 2, 3):
        meal(client, d, items=[fake_item(), pasta()])
    meal(client, 4, items=[fake_item(name="banana ")])
    foods = client.get("/api/food/stats/top?by=food").json()["rows"]
    assert foods[0] == {"name": "Banana", "count": 4, "grams": 472, "kcal": 420}
    meals = client.get("/api/food/stats/top?by=meal").json()["rows"]
    assert meals == [{"name": "Pasta + Banana", "count": 3, "kcal": 455, "saved": False}]


def test_supplement_adherence(client):
    omega = client.post("/api/food/catalog", json={"name": "Omega 3 Plus", "default_unit": "capsule", "default_amount": 2}).json()
    for d in (0, 1, 3):
        client.post(f"/api/food/catalog/{omega['id']}/apply",
                    json={"meal_type": "colazione", "day": at(d)[:10]})
    rows = client.get("/api/food/stats/supplements?days=28").json()["rows"]
    assert len(rows) == 1
    r = rows[0]
    assert r["name"] == "Omega 3 Plus" and r["taken"] == 3 and r["adherence_pct"] == 75 and r["avg_amount"] == 2


def test_supplement_with_different_units_is_one_row(client):
    for d, unit in ((0, "capsula"), (1, "capsula"), (2, "pillola")):
        client.post("/api/meals", json={"meal_type": "colazione", "eaten_at": at(d), "items": [fake_item(
            name="L-teanina", kind="supplement", unit=unit, amount=1, amount_g=0)]})
    rows = client.get("/api/food/stats/supplements?days=28").json()["rows"]
    assert len(rows) == 1 and rows[0]["taken"] == 3 and rows[0]["unit"] == "capsula"
