"""I miei pasti: saved meals, one-tap logging, fixed-dose supplements."""
from datetime import datetime, timedelta

import pytest

from app import config
from app.agent.types import ToolCall, Turn
from app.food import llm

from .test_agent import agent, call, chat, confirm  # noqa: F401  (fixture)
from .test_food import fake_item
from .test_agent import MEALS_IN_LIBREMEAL


def today():
    return datetime.now(config.LOCAL_TZ).date()


def omega(client, **kw):
    data = {"name": "Omega 3 Plus ", "kind": "supplement", "default_unit": "capsule ", "default_amount": 2,
            "calories_100g": 900, "fat_100g": 100, "notes": "1 capsula ≈ 1 g", **kw}
    r = client.post("/api/food/catalog", json=data)
    assert r.status_code == 200, r.text
    return r.json()


def test_catalog_strips_names_and_keeps_fixed_dose(client):
    c = omega(client)
    assert c["name"] == "Omega 3 Plus" and c["default_unit"] == "capsule" and c["default_amount"] == 2
    assert client.post("/api/food/catalog", json={"name": "X", "kind": "boh"}).status_code == 422


def test_saved_meal_crud_and_save_as(client):
    meal = client.post("/api/meals", json={"eaten_at": "2026-11-10T08:00", "meal_type": "colazione",
                                           "items": [fake_item(), fake_item(name="Yogurt", amount=150, unit="g",
                                                                            amount_g=150, estimated_amount=False)]}).json()
    sm = client.post(f"/api/meals/{meal['id']}/save-as", json={}).json()
    assert sm["name"] == "Colazione del 10/11" and sm["meal_type"] == "colazione" and len(sm["items"]) == 2
    assert sm["totals"]["calories"] == pytest.approx(105.0 + 89 * 1.5, abs=0.2)

    sm = client.patch(f"/api/food/saved/{sm['id']}", json={"name": "Colazione solita"}).json()
    assert sm["name"] == "Colazione solita" and len(sm["items"]) == 2
    assert client.patch(f"/api/food/saved/{sm['id']}", json={"meal_type": "brunch"}).status_code == 400
    created = client.post("/api/food/saved", json={"name": "Spuntino", "items": [fake_item()]}).json()
    assert [m["name"] for m in client.get("/api/food/saved").json()["meals"]] == ["Colazione solita", "Spuntino"]
    assert client.delete(f"/api/food/saved/{created['id']}").status_code == 200
    assert client.get(f"/api/food/saved/{created['id']}").status_code == 404


def test_apply_saved_creates_or_extends_meal(client):
    sm = client.post("/api/food/saved", json={"name": "Pranzo", "meal_type": "pranzo", "items": [fake_item()]}).json()
    day = (today() - timedelta(days=1)).isoformat()
    r = client.post(f"/api/food/saved/{sm['id']}/apply", json={"day": day, "meal_type": "pranzo", "factor": 2})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["created"] and out["meal"]["local_time"].startswith(f"{day}T13:00")
    item = out["meal"]["items"][0]
    assert item["amount"] == 2 and item["amount_g"] == 236 and item["calories"] == pytest.approx(210.04)

    again = client.post(f"/api/food/saved/{sm['id']}/apply", json={"day": day, "meal_type": "pranzo"}).json()
    assert not again["created"] and again["meal"]["id"] == out["meal"]["id"] and len(again["meal"]["items"]) == 2
    assert client.get(f"/api/food/saved/{sm['id']}").json()["use_count"] == 2
    assert client.post(f"/api/food/saved/{sm['id']}/apply", json={"meal_type": "merenda"}).status_code == 422


def test_apply_catalog_supplement_with_fixed_dose(client):
    c = omega(client)
    out = client.post(f"/api/food/catalog/{c['id']}/apply", json={"meal_type": "colazione"}).json()
    item = out["meal"]["items"][0]
    assert item["kind"] == "supplement" and item["amount"] == 2 and item["unit"] == "capsule"
    assert item["amount_g"] == 2 and item["calories"] == pytest.approx(18) and item["ref_id"] == f"catalog:{c['id']}"
    assert c["id"] in client.get("/api/food/catalog").json()["taken_today"]

    no_dose = omega(client, name="Magnesio bisglicinato", default_unit="mg", default_amount=0, notes="")
    assert client.post(f"/api/food/catalog/{no_dose['id']}/apply", json={"meal_type": "cena"}).status_code == 400
    mg = client.post(f"/api/food/catalog/{no_dose['id']}/apply", json={"meal_type": "cena", "amount": 300}).json()
    assert mg["meal"]["items"][0]["amount_g"] == pytest.approx(0.3)


def test_log_item_from_history_and_add_to_catalog(client):
    meal = client.post("/api/meals", json={"eaten_at": "2026-11-18T21:00", "meal_type": "cena", "raw_text": "banana",
                                           "items": [fake_item(food_group="frutta")]}).json()
    item = meal["items"][0]

    r = client.post(f"/api/meals/items/{item['id']}/log", json={"meal_type": "spuntino", "day": "2026-11-19", "amount": 2})
    assert r.status_code == 200, r.text
    again = r.json()
    assert again["created"] and again["meal"]["meal_type"] == "spuntino pomeriggio"
    got = again["meal"]["items"][0]
    assert got["name"] == "Banana" and got["amount"] == 2 and got["amount_g"] == pytest.approx(236)
    same = client.post(f"/api/meals/items/{item['id']}/log", json={"meal_type": "spuntino", "day": "2026-11-19"}).json()
    assert not same["created"] and [i["amount"] for i in same["meal"]["items"]] == [2, 1]     # in the same meal

    r = client.post(f"/api/meals/items/{item['id']}/to-catalog", json={"name": "Banana media"})
    assert r.status_code == 200, r.text
    c = r.json()
    assert (c["name"], c["kind"], c["default_unit"], c["default_amount"], c["food_group"]) == ("Banana media", "food", "pz", 1, "frutta")
    assert c["calories_100g"] == 89 and c["notes"] == "1 pz ≈ 118 g"
    logged = client.post(f"/api/food/catalog/{c['id']}/apply", json={"meal_type": "pranzo", "day": "2026-11-20"}).json()
    assert logged["meal"]["items"][0]["amount_g"] == pytest.approx(118)                       # in pieces thanks to the note
    assert client.post(f"/api/meals/items/{item['id']}/to-catalog", json={"name": "banana media"}).status_code == 400


def test_daily_supplements_grouped_by_catalog_entry(client):
    c = omega(client)
    now = datetime.now(config.LOCAL_TZ).replace(tzinfo=None, microsecond=0).isoformat()
    ref = {"source": "catalog", "ref_id": f"catalog:{c['id']}", "kind": "supplement", "unit": "capsule",
           "amount": 1, "amount_g": 1, "estimated_amount": False}
    client.post("/api/meals", json={"eaten_at": now, "items": [fake_item(**ref, name="Omega 3 Plus")]})
    client.post("/api/meals", json={"eaten_at": now, "items": [fake_item(**ref, name="Omega-3 Nutrilife")]})
    supp = client.get("/api/meals/daily?days=1").json()["days"][-1]["supplements"]
    assert supp == [{"name": "Omega 3 Plus", "unit": "capsule", "amount": 2, "catalog_id": c["id"]}]


def test_ground_uses_catalog_unit_for_supplement_synonyms():
    row = {"id": "catalog:7", "source": "catalog", "kind": "supplement", "name": "L-teanina", "brand": "",
           "default_unit": "capsula", **{f"{m}_100g": 0 for m in llm.MACROS}}
    pill = fake_item(ref_id="catalog:7", source="catalog", name="L-teanina", unit="pillola", amount=1, amount_g=0)
    mg = fake_item(ref_id="catalog:7", source="catalog", name="L-teanina", unit="mg", amount=200, amount_g=0.2)
    llm._ground(pill, {"catalog:7": row})
    llm._ground(mg, {"catalog:7": row})
    assert pill["unit"] == "capsula" and pill["kind"] == "supplement" and mg["unit"] == "mg"


@MEALS_IN_LIBREMEAL
def test_agent_logs_catalog_item_and_saved_meal_with_undo(client, agent):
    c = omega(client)
    sm = client.post("/api/food/saved", json={"name": "Colazione solita", "meal_type": "colazione",
                                              "items": [fake_item()]}).json()
    agent(call("log_catalog_item", item_id=c["id"], meal_type="colazione"))
    ev = chat(client, "ho preso l'omega 3")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert "Omega 3 Plus 2 capsule" in pending["title"] and pending["details"][0].startswith("Nuovo pasto")
    confirm(client, ev[0]["conversation_id"], pending["id"])
    meals = client.get("/api/meals").json()["meals"]
    assert len(meals) == 1 and meals[0]["meal_type"] == "colazione"

    agent(call("log_saved_meal", saved_meal_id=sm["id"], meal_type="colazione"))
    ev = chat(client, "colazione solita")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert pending["details"][0].startswith("Aggiunto alla colazione")
    confirm(client, ev[0]["conversation_id"], pending["id"])
    assert len(client.get("/api/meals").json()["meals"][0]["items"]) == 2
    client.post(f"/api/agent/actions/{pending['id']}/undo")
    assert len(client.get("/api/meals").json()["meals"][0]["items"]) == 1          # only the added items removed


@MEALS_IN_LIBREMEAL
def test_agent_saves_meal_template_from_history(client, agent):
    meal = client.post("/api/meals", json={"meal_type": "pranzo", "items": [fake_item()]}).json()
    agent(Turn(tool_calls=[ToolCall(id="c-save", name="save_meal_template",
                                    args={"name": "Pranzo veloce", "meal_id": meal["id"]})]))
    ev = chat(client, "salva il pranzo di oggi")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    confirm(client, ev[0]["conversation_id"], pending["id"])
    saved = client.get("/api/food/saved").json()["meals"]
    assert [s["name"] for s in saved] == ["Pranzo veloce"] and saved[0]["items"][0]["name"] == "Banana"
    client.post(f"/api/agent/actions/{pending['id']}/undo")
    assert client.get("/api/food/saved").json()["meals"] == []


def test_catalog_rejects_duplicate_names(client):
    assert client.post("/api/food/catalog", json={"name": " omega 3", "default_unit": "capsule"}).status_code == 400
    cid = client.post("/api/food/catalog", json={"name": "Zinco", "default_unit": "mg"}).json()["id"]
    assert client.patch(f"/api/food/catalog/{cid}", json={"name": "Magnesio"}).status_code == 400
    assert client.patch(f"/api/food/catalog/{cid}", json={"name": "Zinco", "default_amount": 10}).status_code == 200
