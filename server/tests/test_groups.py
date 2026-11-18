"""Gruppi alimentari e tipo di obiettivo."""
from sqlmodel import Session, select

from app.db import get_engine
from app.food import groups
from app.models import CatalogItem, MealItem

from .test_food import fake_item


def test_meal_items_keep_valid_groups_only(client):
    meal = client.post("/api/meals", json={"items": [
        fake_item(food_group="frutta"), fake_item(name="Boh", food_group="pizza?"),
        fake_item(kind="supplement", name="Creatina", food_group="frutta"),
    ]}).json()
    assert [i["food_group"] for i in meal["items"]] == ["frutta", "", "integratore"]


def test_backfill_classifies_distinct_names_once(client):
    client.post("/api/meals", json={"items": [fake_item(food_group=""), fake_item(food_group=""),
                                              fake_item(name="Prosciutto crudo", food_group="")]})
    client.post("/api/meals", json={"items": [fake_item(kind="supplement", name="Omega 3", food_group="")]})
    calls = []

    def fake_classify(foods):
        calls.append([f["name"] for f in foods])
        return {f["i"]: {"Banana": "frutta", "Prosciutto crudo": "carne_lavorata"}.get(f["name"], "boh") for f in foods}

    with Session(get_engine()) as s:
        s.add(CatalogItem(name="Pane di casa", kind="food"))
        s.commit()
        out = groups.backfill(s, classify=fake_classify)
        rows = {(i.name, i.food_group) for i in s.exec(select(MealItem)).all()}
        cat = s.exec(select(CatalogItem).where(CatalogItem.name == "Pane di casa")).one()
    assert out["classified"] == 3 and sorted(calls[0]) == ["Banana", "Pane di casa", "Prosciutto crudo"]
    assert rows == {("Banana", "frutta"), ("Prosciutto crudo", "carne_lavorata"), ("Omega 3", "integratore")}
    assert cat.food_group == "altro"                                          # risposta non valida -> altro
    assert client.get("/api/food/groups").json()["missing"] == 0


def test_goal_type_saved_and_validated(client):
    r = client.put("/api/food/goals", json={"goal": "cut", "target_rate_pct": -0.7, "calories": 2200})
    assert r.status_code == 200, r.text
    assert r.json()["goals"]["goal"] == "cut" and r.json()["goals"]["target_rate_pct"] == -0.7
    assert client.put("/api/food/goals", json={"goal": "dimagrire"}).status_code == 422
    assert client.get("/api/food/goals").json()["goals"]["goal"] == "cut"
