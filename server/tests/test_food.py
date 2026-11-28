import json
from datetime import date, datetime, timedelta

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
        "amount": 1, "unit": "pz", "amount_g": 118, "estimated_amount": True,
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


def test_analyze_split_divides_meals_and_fills_times(client, food_on, monkeypatch):
    from app.food import day
    now = day.now_local()
    yesterday = (now - timedelta(days=1)).date().isoformat()
    monkeypatch.setattr(day, "_ask_split", lambda text, now: [
        {"meal_type": "colazione", "day": yesterday, "time": "", "text": "yogurt"},
        {"meal_type": "merenda?", "day": "1999-01-01", "time": "17:15", "text": "una mela"},
        {"meal_type": "cena", "day": yesterday, "time": "21:00", "text": "pizza"},
    ])
    seen = []

    def fake_analyze(text, emit):
        seen.append(text)
        emit("🔎", f"Cerco «{text}»")
        return [fake_item(name=text)]
    monkeypatch.setattr(llm, "analyze_meal", fake_analyze)

    events = [json.loads(line) for line in client.post("/api/food/analyze", json={"query": "ieri yogurt, mela, pizza", "split": True}).text.splitlines()]
    meals = events[-1]["meals"]
    assert events[-1]["type"] == "result" and sorted(seen) == ["pizza", "una mela", "yogurt"]
    assert [m["meal_type"] for m in meals] == ["colazione", "spuntino pomeriggio", "cena"]       # tipo sconosciuto: dall'ora
    assert meals[0]["eaten_at"] == f"{yesterday}T08:00" and meals[2]["eaten_at"] == f"{yesterday}T21:00"
    assert meals[1]["eaten_at"] == f"{now.date().isoformat()}T17:15"                     # data assurda: oggi
    assert meals[2]["foods"][0]["name"] == "pizza"
    assert any(e.get("text", "").startswith("cena: Cerco") for e in events)


def test_split_falls_back_to_one_meal_now(monkeypatch):
    from app.food import day
    def boom(text, now):
        raise RuntimeError("rete giù")
    monkeypatch.setattr(day, "_ask_split", boom)
    now = datetime(2026, 11, 16, 13, 20)
    out = day.split_meals("pasta e mela", lambda *a: None, now)
    assert out == [{"meal_type": "pranzo", "eaten_at": now, "text": "pasta e mela"}]


def test_split_stops_when_model_unavailable(monkeypatch):
    from google.genai.errors import ServerError
    from app.food import day, llm
    def busy(text, now):
        raise ServerError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
    monkeypatch.setattr(day, "_ask_split", busy)
    called = []
    monkeypatch.setattr(llm, "analyze_meal", lambda *a: called.append(a))
    steps = []
    with pytest.raises(llm.ModelUnavailable, match="sovraccarico"):
        day.plan_meals("pasta e mela", lambda icon, msg, level="info": steps.append(level))
    assert not called and steps[-1] == "error"           # nessuna analisi di ripiego


def test_meal_datetime_rules():
    from app.food import day
    now = datetime(2026, 11, 16, 13, 20)
    assert day.meal_datetime("pranzo", None, None, now) == datetime(2026, 11, 16, 13, 0)  # anche se è il pasto di quest'ora
    assert day.meal_datetime("cena", None, None, datetime(2026, 11, 16, 22, 36)) == datetime(2026, 11, 16, 21, 0)
    assert day.meal_datetime("colazione", None, None, now) == datetime(2026, 11, 16, 8, 0)
    assert day.meal_datetime("cena", date(2026, 11, 15), None, now) == datetime(2026, 11, 15, 21, 0)
    assert day.meal_datetime("cena", None, "21:30", now) == datetime(2026, 11, 16, 21, 30)
    assert day.meal_datetime("colazione", None, None, datetime(2026, 11, 16, 3, 4)) == datetime(2026, 11, 16, 8, 0)  # di notte


def test_post_meal_adds_to_same_type_same_day(client):
    first = client.post("/api/meals", json={"eaten_at": "2026-11-19T21:00", "meal_type": "cena", "raw_text": "nuggets",
                                            "items": [fake_item(name="Nuggets")]}).json()
    again = client.post("/api/meals", json={"eaten_at": "2026-11-19T22:47", "meal_type": "cena", "raw_text": "olio",
                                            "items": [fake_item(name="Olio")]}).json()
    assert again["id"] == first["id"] and [i["name"] for i in again["items"]] == ["Nuggets", "Olio"]
    assert again["raw_text"] == "nuggets\nolio" and again["local_time"].startswith("2026-11-19T21:00")   # tiene il suo orario
    other = client.post("/api/meals", json={"eaten_at": "2026-11-19T13:00", "meal_type": "pranzo",
                                            "items": [fake_item()]}).json()
    next_day = client.post("/api/meals", json={"eaten_at": "2026-11-20T21:00", "meal_type": "cena",
                                               "items": [fake_item()]}).json()
    untyped = client.post("/api/meals", json={"eaten_at": "2026-11-19T21:00", "items": [fake_item()]}).json()
    assert len({first["id"], other["id"], next_day["id"], untyped["id"]}) == 4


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
    assert today["supplements"] == [{"name": "Creatina monoidrato", "unit": "g", "amount": 6, "catalog_id": None}]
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
    unknown = fake_item(ref_id="nessuno", name="Sconosciuto")
    assert llm._ground(unknown, seen) is False
    assert unknown["source"] == "ai" and unknown["ref_id"] is None        # non dal DB: stima del modello, segnalata
    assert unknown["base_calories_100g"] == 89                           # i valori del modello restano


def test_log_meal_compat_shape(client, food_on, monkeypatch):
    monkeypatch.setattr(llm, "analyze_meal", lambda text, emit: [fake_item(final_calories=105, final_protein=1.3,
                                                                           final_carbs=26.9, final_fat=0.4)])
    r = client.post("/api/log_meal", json={"query": "una banana"}, headers={"Authorization": ""})
    assert r.status_code == 200
    f = r.json()["foods"][0]
    assert f["db_id"] == "123" and f["final_calories"] == 105
    assert set(f) == {"db_id", "name", "brand", "amount_g", "base_calories_100g", "base_protein_100g",
                      "base_carbs_100g", "base_fat_100g", "final_calories", "final_protein", "final_carbs", "final_fat"}


def test_fill_fiber_only_for_db_foods_with_zero_fiber(monkeypatch):
    asked = []

    def fake_estimate(items):
        asked.extend(items)
        return {x["i"]: {"Mela": 2.4, "Yogurt da bere": 0, "Strano": 80}.get(x["name"], 0) for x in items}

    monkeypatch.setattr(llm, "_estimate_fiber", fake_estimate)
    foods = [
        fake_item(name="Mela", amount_g=180, base_carbs_100g=14, base_fiber_100g=0),
        fake_item(name="Yogurt da bere", amount_g=200, base_fiber_100g=0),
        fake_item(name="Banana", base_fiber_100g=2.7),                                   # c'è già: non si tocca
        fake_item(name="Fiocchi", source="catalog", base_fiber_100g=0),                  # catalogo: valori dell'utente
        fake_item(name="Creatina", kind="supplement", base_fiber_100g=0),
        fake_item(name="Strano", amount_g=100, base_protein_100g=20, base_carbs_100g=40, base_fat_100g=30,
                  base_fiber_100g=0),
    ]
    assert llm._fill_fiber(foods) == 2
    assert [x["name"] for x in asked] == ["Mela", "Yogurt da bere", "Strano"]
    assert "fiber_100g" not in asked[0]                     # al modello non si passa lo zero del DB
    assert foods[0]["base_fiber_100g"] == 2.4 and foods[0]["final_fiber"] == 4.32
    assert foods[0]["base_carbs_100g"] == 14                # gli altri valori restano quelli del DB
    assert foods[1]["base_fiber_100g"] == 0                 # lo yogurt resta senza fibre
    assert foods[2]["base_fiber_100g"] == 2.7
    assert foods[5]["base_fiber_100g"] == 10                # tetto: 100 - 20 - 40 - 30


def test_fill_fiber_keeps_zero_when_the_model_fails(monkeypatch):
    def boom(items):
        raise RuntimeError("quota")
    monkeypatch.setattr(llm, "_estimate_fiber", boom)
    foods = [fake_item(name="Mela", base_fiber_100g=0)]
    assert llm._fill_fiber(foods) == 0 and foods[0]["base_fiber_100g"] == 0


def test_patch_item_per100_values(client):
    meal = client.post("/api/meals", json={"items": [fake_item(name="Mais", amount_g=140, base_fiber_100g=0)]}).json()
    iid = meal["items"][0]["id"]
    r = client.patch(f"/api/meal-items/{iid}", json={"base_fiber_100g": 2.5, "base_calories_100g": 80})
    assert r.status_code == 200, r.text
    it = r.json()["items"][0]
    assert it["base_fiber_100g"] == 2.5 and it["fiber"] == pytest.approx(3.5)
    assert it["calories"] == pytest.approx(112) and it["base_protein_100g"] == 1.1 and it["amount_g"] == 140
    assert client.patch(f"/api/meal-items/{iid}", json={"base_fiber_100g": 150}).status_code == 422
    assert client.patch(f"/api/meal-items/{iid}", json={"base_carbs_100g": 90, "base_fat_100g": 30}).status_code == 400


def test_patch_item_amount_scales_grams(client):
    """«2 pz» di una voce da «1 pz (≈25 g)»: i grammi, e le calorie, raddoppiano."""
    meal = client.post("/api/meals", json={"items": [fake_item(name="Stick", amount=1, unit="pz", amount_g=25)]}).json()
    iid = meal["items"][0]["id"]
    it = client.patch(f"/api/meal-items/{iid}", json={"amount": 2}).json()["items"][0]
    assert it["amount"] == 2 and it["unit"] == "pz" and it["amount_g"] == 50 and it["estimated_amount"]
    it = client.patch(f"/api/meal-items/{iid}", json={"amount_g": 52}).json()["items"][0]
    assert it["amount"] == 52 and it["unit"] == "g" and it["amount_g"] == 52
    it = client.patch(f"/api/meal-items/{iid}", json={"amount": 30}).json()["items"][0]
    assert it["amount_g"] == 30

def test_counted_food_saved_as_g_becomes_pieces(client):
    """«1 banana» salvata come «1 g (≈118 g)» diventa «1 pz»; i grammi stimati veri restano in g."""
    meal = client.post("/api/meals", json={"items": [
        fake_item(unit="g"),                                                  # errore del modello
        fake_item(name="Burro di arachidi", amount=30, unit="g", amount_g=30),  # 2 cucchiai -> 30 g stimati
        fake_item(name="Pasta", amount=80, unit="g", amount_g=80, estimated_amount=False),
        fake_item(kind="supplement", name="Omega 3", amount=2, unit="g", amount_g=2.5),
    ]}).json()
    assert [i["unit"] for i in meal["items"]] == ["pz", "g", "g", "g"]
    assert meal["items"][0]["calories"] == pytest.approx(105.02)


def test_data_fix_turns_old_counted_items_into_pieces(client):
    from sqlmodel import Session, select
    from app import db
    from app.models import Meal, MealItem
    engine = db.get_engine()
    with Session(engine) as s:
        meal = Meal(eaten_at=datetime(2026, 11, 1, 12))
        s.add(meal); s.flush()
        s.add(MealItem(meal_id=meal.id, name="Mela", amount=1, unit="g", amount_g=150, estimated_amount=True))
        s.add(MealItem(meal_id=meal.id, name="Riso", amount=70, unit="g", amount_g=70, estimated_amount=True))
        s.commit()
    db._fix_data(engine)
    db._fix_data(engine)                                                      # idempotente
    with Session(engine) as s:
        assert [i.unit for i in s.exec(select(MealItem).order_by(MealItem.id))] == ["pz", "g"]


def test_analyze_result_normalizes_units(client, food_on, monkeypatch):
    from app.food import service
    foods = [fake_item(unit="g")]
    for f in foods:
        service.normalize_unit(f)
    assert foods[0]["unit"] == "pz"


# ---------- analisi in background ----------

def _wait(client, aid, status="done", tries=200):
    import time
    for _ in range(tries):
        a = client.get(f"/api/food/analyses/{aid}").json()
        if a["status"] == status:
            return a
        time.sleep(0.02)
    raise AssertionError(f"analisi {aid} ancora {a['status']}")


def test_background_analysis_survives_reload(client, food_on, monkeypatch):
    import threading
    from app.food import day
    gate = threading.Event()

    def fake_plan(text, emit):
        emit("🔎", "Cerco «banana»")
        gate.wait(5)                                         # resta «running» finché il test non lo sblocca
        emit("📊", "3 risultati")
        return [{"meal_type": "colazione", "eaten_at": "2026-11-18T08:00", "text": text, "foods": [fake_item()]}]
    monkeypatch.setattr(day, "plan_meals", fake_plan)

    aid = client.post("/api/food/analyses", json={"query": "una banana"}).json()["id"]
    cur = client.get("/api/food/analyses/current").json()["analysis"]      # «ricarica»: la ritrova
    assert cur["id"] == aid and cur["status"] == "running" and cur["query"] == "una banana"
    gate.set()
    a = _wait(client, aid)
    assert [s["text"] for s in a["steps"]] == ["Cerco «banana»", "3 risultati"]
    assert client.get(f"/api/food/analyses/{aid}?after=1").json()["steps"][0]["text"] == "3 risultati"
    assert a["result"]["meals"][0]["foods"][0]["name"] == "Banana" and a["draft"] is None

    draft = {"text": "una banana", "meals": [{"meal_type": "spuntino", "eaten_at": "2026-11-17T10:30", "items": []}]}
    assert client.put(f"/api/food/analyses/{aid}/draft", json={"draft": draft}).status_code == 200
    assert client.get("/api/food/analyses/current").json()["analysis"]["draft"] == draft

    assert client.post(f"/api/food/analyses/{aid}/close").status_code == 200
    assert client.get("/api/food/analyses/current").json()["analysis"] is None
    assert client.put(f"/api/food/analyses/{aid}/draft", json={"draft": draft}).status_code == 400


def test_background_analysis_error_and_replacement(client, food_on, monkeypatch):
    from app.food import day

    def boom(text, emit):
        raise RuntimeError("modello in crisi")
    monkeypatch.setattr(day, "plan_meals", boom)
    first = client.post("/api/food/analyses", json={"query": "pasta"}).json()["id"]
    assert _wait(client, first, "error")["error"] == "modello in crisi"
    second = client.post("/api/food/analyses", json={"query": "riso"}).json()["id"]
    assert client.get(f"/api/food/analyses/{first}").json()["status"] == "closed"   # sostituita
    _wait(client, second, "error")
    assert client.post("/api/food/analyses", json={"query": "x"}).status_code == 400
    assert client.get("/api/food/analyses/current", headers={"Authorization": ""}).status_code == 401


def test_running_analysis_marked_interrupted_on_restart(client):
    from sqlmodel import Session
    from app.db import get_engine
    from app.food import jobs
    from app.models import FoodAnalysis
    with Session(get_engine()) as s:
        s.add(FoodAnalysis(query="pizza"))
        s.commit()
        jobs.recover(s)
    a = client.get("/api/food/analyses/current").json()["analysis"]
    assert a["status"] == "error" and "riavvio" in a["error"]


def test_analysis_stream_ends_even_if_console_cannot_print(client, food_on, monkeypatch):
    """Su una console senza UTF-8 la print delle emoji fallisce: l'analisi deve finire lo stesso."""
    import builtins
    real_print = builtins.print

    def broken_print(*a, **k):
        raise UnicodeEncodeError("charmap", "x", 0, 1, "character maps to <undefined>")

    def failing(text, emit):
        emit("🔎", "Cerco «banana»")
        raise RuntimeError("modello non disponibile")
    monkeypatch.setattr(llm, "analyze_meal", failing)
    monkeypatch.setattr(builtins, "print", broken_print)
    try:
        r = client.post("/api/food/analyze", json={"query": "una banana"})
    finally:
        builtins.print = real_print
    events = [json.loads(line) for line in r.text.splitlines()]
    assert [e["type"] for e in events] == ["step", "error"] and "non disponibile" in events[-1]["detail"]


def test_snack_types_by_time(client):
    from app.food.day import guess_meal_type, normalize_meal_type
    at = lambda h, m=0: datetime(2026, 11, 27, h, m)
    assert [guess_meal_type(at(h)) for h in (2, 8, 11, 13, 17, 20, 23)] == [
        "spuntino sera", "colazione", "spuntino mattina", "pranzo", "spuntino pomeriggio", "cena", "spuntino sera"]
    assert normalize_meal_type("spuntino", at(10, 30)) == "spuntino mattina"
    assert normalize_meal_type("spuntino", at(13)) == "spuntino pomeriggio"      # ora di un pasto principale
    assert normalize_meal_type("spuntino") == "spuntino pomeriggio" and normalize_meal_type("cena") == "cena"
    # il vecchio «spuntino» dalle API diventa quello della sua fascia
    meal = client.post("/api/meals", json={"eaten_at": "2026-11-18T23:15", "meal_type": "spuntino",
                                           "items": [fake_item()]}).json()
    assert meal["meal_type"] == "spuntino sera"
