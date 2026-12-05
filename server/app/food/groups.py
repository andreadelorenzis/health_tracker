"""Food groups of meal items: the basis of the nutrition score and of the analyses.

The group is assigned by the model during meal analysis (`food_group` field of FoodLog). For the history and for
items that arrived without a group there is the backfill: one Gemini call classifies the distinct names in batches.
Supplements are always «integratore», without asking the model.
"""
import json
import threading

from pydantic import BaseModel
from sqlalchemy import or_
from sqlmodel import Session, select

from .. import config
from ..models import CatalogItem, MealItem, SavedMealItem

GROUPS = {
    "frutta": "Frutta",
    "verdura": "Verdura",
    "legumi": "Legumi",
    "frutta_secca": "Frutta secca e semi",
    "cereali_integrali": "Cereali integrali",
    "cereali_raffinati": "Cereali raffinati",
    "latticini": "Latte e latticini",
    "uova": "Uova",
    "pesce": "Pesce",
    "carne_bianca": "Carne bianca",
    "carne_rossa": "Carne rossa",
    "carne_lavorata": "Carne lavorata",
    "grassi_aggiunti": "Oli e grassi",
    "dolci": "Dolci e snack",
    "bevande_zuccherate": "Bevande zuccherate",
    "alcol": "Alcolici",
    "piatto_misto": "Piatto misto",
    "integratore": "Integratore",
    "altro": "Altro",
}

DESCRIPTION = (
    "Food group, one of: " + ", ".join(k for k in GROUPS if k != "integratore") + ". "
    "frutta = fresh/dried fruit (not juice with added sugar); verdura = vegetables, salad, tomato sauce, potatoes count "
    "as cereali_raffinati; legumi = beans, lentils, chickpeas, peas, soy, tofu; frutta_secca = nuts, seeds, peanut butter; "
    "cereali_integrali = wholegrain bread/pasta/rice, oats, bran, muesli without sugar; cereali_raffinati = white "
    "bread/pasta/rice, crackers, rusks, potatoes, pizza base; latticini = milk, yogurt, cheese, kefir, whey protein; "
    "carne_rossa = beef, pork, veal, lamb, horse; carne_lavorata = ham, salami, bresaola, sausages, bacon, wurstel; "
    "carne_bianca = chicken, turkey, rabbit; grassi_aggiunti = olive oil, butter, oils, mayonnaise; dolci = sweets, "
    "biscuits, cakes, chocolate, ice cream, jam, sugar, honey, chips; bevande_zuccherate = soft drinks, sweetened juices, "
    "energy drinks; alcol = wine, beer, spirits; piatto_misto = composite dishes that cannot be split (lasagne, "
    "sandwich from a bar, ready meals); altro = water, coffee, tea, spices, sauces, anything else."
)


def normalize(group: str | None, kind: str = "food") -> str:
    if kind == "supplement":
        return "integratore"
    g = (group or "").strip().casefold().replace(" ", "_")
    return g if g in GROUPS else ""


# ---------- backfill ----------

class _Item(BaseModel):
    i: int
    food_group: str


class _Items(BaseModel):
    items: list[_Item]


_PROMPT = """Classify each food into exactly one food group. Foods are often Italian; use the name, the brand and the
macros per 100 g to understand what each food is.

{description}

Foods (JSON):
{foods}"""

BATCH = 60
_lock = threading.Lock()
status = {"running": False, "done": 0, "todo": 0, "error": None}


def _classify(foods: list[dict]) -> dict[int, str]:
    from . import model
    out = model.ask_json(_PROMPT.format(description=DESCRIPTION, foods=json.dumps(foods, ensure_ascii=False)), _Items)
    return {x["i"]: x["food_group"] for x in out.get("items", []) if isinstance(x, dict) and "i" in x}


def _missing(session: Session) -> list[tuple]:
    """Distinct (name, brand, kcal, P, C, F) of items without a group (meals, saved meals, food catalog)."""
    keys = {}
    for model in (MealItem, SavedMealItem):
        for r in session.exec(select(model).where(model.food_group == "", model.kind == "food")).all():
            keys.setdefault((r.name, r.brand or ""), (r.base_calories_100g, r.base_protein_100g, r.base_carbs_100g,
                                                      r.base_fat_100g))
    for c in session.exec(select(CatalogItem).where(CatalogItem.food_group == "", CatalogItem.kind == "food")).all():
        keys.setdefault((c.name, ""), (c.calories_100g, c.protein_100g, c.carbs_100g, c.fat_100g))
    return [(*k, *v) for k, v in keys.items()]


def _apply(session: Session, name: str, brand: str, group: str) -> None:
    for model in (MealItem, SavedMealItem):
        brand_cond = or_(model.brand == brand, model.brand.is_(None)) if not brand else model.brand == brand
        for r in session.exec(select(model).where(model.food_group == "", model.kind == "food",
                                                  model.name == name, brand_cond)).all():
            r.food_group = group
            session.add(r)
    if not brand:
        for c in session.exec(select(CatalogItem).where(CatalogItem.food_group == "", CatalogItem.name == name)).all():
            c.food_group = group
            session.add(c)


def backfill(session: Session, classify=None) -> dict:
    """Assigns the group to items that have none. Supplements right away, foods with the model in batches."""
    classify = classify or _classify
    for model in (MealItem, SavedMealItem):
        for r in session.exec(select(model).where(model.kind == "supplement", model.food_group != "integratore")).all():
            r.food_group = "integratore"
            session.add(r)
    for c in session.exec(select(CatalogItem).where(CatalogItem.kind == "supplement",
                                                    CatalogItem.food_group != "integratore")).all():
        c.food_group = "integratore"
        session.add(c)
    session.commit()
    todo = _missing(session)
    status.update(todo=len(todo), done=0, error=None)
    for start in range(0, len(todo), BATCH):
        chunk = todo[start:start + BATCH]
        foods = [{"i": n, "name": name, "brand": brand, "kcal_100g": kcal, "protein_100g": p, "carbs_100g": c,
                  "fat_100g": f} for n, (name, brand, kcal, p, c, f) in enumerate(chunk)]
        out = classify(foods)
        for n, (name, brand, *_rest) in enumerate(chunk):
            group = normalize(out.get(n)) or "altro"
            _apply(session, name, brand, group)
        session.commit()
        status["done"] += len(chunk)
    return {"classified": len(todo)}


def start_backfill() -> bool:
    """Backfill in a thread (at startup or from Settings). False if already running or Gemini is missing."""
    from .. import food
    from ..db import get_engine
    if not food.enabled() or not _lock.acquire(blocking=False):
        return False

    def run():
        status.update(running=True, error=None)
        try:
            with Session(get_engine()) as s:
                out = backfill(s)
            if out["classified"]:
                print(f"[food] gruppi alimentari assegnati a {out['classified']} alimenti", flush=True)
        except Exception as e:
            status["error"] = str(e)
            print(f"[food] gruppi alimentari non assegnati: {e}", flush=True)
        finally:
            status["running"] = False
            _lock.release()

    threading.Thread(target=run, daemon=True, name="food-groups").start()
    return True
