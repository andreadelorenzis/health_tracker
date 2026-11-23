"""Punteggio dell'alimentazione: componenti con valori calcolati a mano."""
from datetime import date, datetime, timedelta

import pytest

from app import config
from app.food import score

from .test_food import fake_item


def food(name, grams, group, kcal, p=0, c=0, f=0, fib=0):
    return fake_item(name=name, amount=grams, unit="g", amount_g=grams, estimated_amount=False, food_group=group,
                     base_calories_100g=kcal, base_protein_100g=p, base_carbs_100g=c, base_fat_100g=f, base_fiber_100g=fib)


DAY = [food("Zucchine", 300, "verdura", 20, 1.5, 3, 0.2, 2), food("Riso integrale", 100, "cereali_integrali", 350, 8, 75, 2.5, 3.5),
       food("Pollo", 200, "carne_bianca", 110, 23, 0, 1.2), food("Mela", 200, "frutta", 52, 0, 14, 0.2, 2.4)]   # 734 kcal


def last_week_start():
    t = datetime.now(config.LOCAL_TZ).date()
    return t - timedelta(days=t.weekday() + 7)


def test_linear_and_band_helpers():
    assert score._lin(75, 0, 150) == 5 and score._lin(200, 0, 150) == 10 and score._lin(100, 150, 50) == 5
    assert score._band(3, -5, 5, 20, 40) == 40 and score._band(15, -5, 5, 20, 40) == 20 and score._band(-30, -5, 5, 20, 40) == 0


def test_weight_rate_needs_three_points_over_a_week():
    d0 = date(2026, 11, 1)
    pts = [(d0, 80.0), (d0 + timedelta(days=7), 79.6), (d0 + timedelta(days=14), 79.2)]
    assert score.weight_rate(pts) == pytest.approx(-0.5, abs=0.01)
    assert score.weight_rate(pts[:2]) is None
    assert score.weight_rate([(d0, 80), (d0 + timedelta(days=1), 80), (d0 + timedelta(days=2), 79)]) is None


def test_weekly_score_from_food_groups(client):
    client.put("/api/food/goals", json={"goal": "cut", "calories": 734})
    start = last_week_start()
    for d in range(4):
        client.post("/api/meals", json={"eaten_at": f"{start + timedelta(days=d)}T13:00", "meal_type": "pranzo", "items": DAY})
    weeks = client.get("/api/food/score?weeks=2").json()["weeks"]
    last, cur = weeks
    assert cur["total"] is None or cur["logged_days"] >= 4
    assert last["logged_days"] == 4 and not last["current"]
    comps = {c["key"]: c["score"] for c in last["health"]["components"]}
    assert comps["verdura"] == 10 and comps["frutta"] == 10 and comps["legumi_frutta_secca"] == 0
    assert comps["integrali"] == 10 and comps["fibre"] == 10 and comps["pesce"] == 0
    assert comps["carne_rossa"] == 10 and comps["zuccheri"] == 10 and comps["alcol"] == 10
    assert comps["macro"] == pytest.approx(6.7)                                 # grassi al 7%: sotto il 20% di 13 punti
    assert last["health"]["score"] == 77
    goal = last["goal"]
    assert goal["score"] == 100 and {c["key"] for c in goal["components"]} == {"energia", "costanza"}
    assert goal["note"]                                                         # niente peso né proteine: ridistribuito
    assert last["total"] == 88


def test_default_healthy_goal_ignores_default_calories(client):
    """Senza obiettivi: dieta sana; le 2000 kcal predefinite non contano, le proteine in g/kg sì (0,8-1,6)."""
    client.post("/api/gym/measurements", json={"kind": "weight", "value": 70})
    start = last_week_start()
    for d in range(4):
        client.post("/api/meals", json={"eaten_at": f"{start + timedelta(days=d)}T13:00", "meal_type": "pranzo", "items": DAY})
    out = client.get("/api/food/score?weeks=2").json()
    goal = out["weeks"][0]["goal"]
    assert out["goal"] == "healthy" and goal["goal"] == "healthy"
    comps = {c["key"]: c for c in goal["components"]}
    assert set(comps) == {"proteine"} and comps["proteine"]["target"] == "0,8–1,6"
    assert comps["proteine"]["score"] == 30                                     # 58 g / 70 kg = 0,83 g/kg


def test_score_needs_four_days(client):
    start = last_week_start()
    for d in range(3):
        client.post("/api/meals", json={"eaten_at": f"{start + timedelta(days=d)}T13:00", "items": DAY})
    last = client.get("/api/food/score?weeks=2").json()["weeks"][0]
    assert last["logged_days"] == 3 and last["total"] is None


def test_red_meat_sweets_alcohol_lower_the_score(client):
    start = last_week_start()
    bad = [food("Salame", 100, "carne_lavorata", 400, 25, 1, 33), food("Biscotti", 100, "dolci", 480, 6, 70, 20),
           food("Vino rosso", 300, "alcol", 85, 0, 2.6, 0)]
    for d in range(4):
        client.post("/api/meals", json={"eaten_at": f"{start + timedelta(days=d)}T20:00", "items": bad})
    comps = {c["key"]: c for c in client.get("/api/food/score?weeks=2").json()["weeks"][0]["health"]["components"]}
    assert comps["carne_rossa"]["score"] == 0 and comps["carne_rossa"]["value"] == 200
    assert comps["zuccheri"]["score"] == 0
    assert comps["alcol"]["value"] == pytest.approx(32.0, abs=0.1) and comps["alcol"]["score"] == 0
