"""«I miei pasti»: saved meals and one-tap logging of a saved meal or a catalog item.

No AI: items already have their values per 100 g, logging just means copying them into a meal. If that day
already has a meal of the same type, the items are added to it (e.g. the breakfast supplement), otherwise
the meal is created at the typical time (or the given one).
"""
import re
from datetime import date, datetime

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlmodel import Session, select

from .. import config
from ..errors import NotFound, ServiceError
from ..models import CatalogItem, Meal, MealItem, SavedMeal, SavedMealItem, utcnow
from ..timeutil import iso, local
from . import day as meal_day
from . import service
from .service import MACROS, MealIn, MealItemIn

_ITEM_FIELDS = ("kind", "source", "ref_id", "name", "brand", "amount", "unit", "amount_g", "estimated_amount", "food_group",
                *(f"base_{m}_100g" for m in MACROS))


class SavedMealIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    meal_type: str | None = None
    notes: str = Field("", max_length=500)
    items: list[MealItemIn] = Field(min_length=1, max_length=50)

    @field_validator("name", "notes", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("meal_type")
    @classmethod
    def _type(cls, v):
        v = meal_day.normalize_meal_type(v)
        if v is not None and v not in meal_day.MEAL_TYPES:
            raise ValueError(f"tipo di pasto non valido: {v}")
        return v


class ApplyIn(BaseModel):
    """Where to log: local day (default today), meal type, optional HH:MM time."""
    day: date | None = None
    meal_type: str
    time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    factor: float = Field(1.0, gt=0, le=10, description="Moltiplicatore delle quantità (pasti salvati)")
    amount: float | None = Field(None, gt=0, le=100000, description="Quantità (voci del catalogo); default la dose fissa")

    @field_validator("meal_type")
    @classmethod
    def _type(cls, v):
        v = meal_day.normalize_meal_type(v)
        if v not in meal_day.MEAL_TYPES:
            raise ValueError(f"tipo di pasto non valido: {v}")
        return v


# ---------- saved meals ----------

def _items(session: Session, saved_id: int) -> list[SavedMealItem]:
    return list(session.exec(select(SavedMealItem).where(SavedMealItem.saved_meal_id == saved_id)
                             .order_by(SavedMealItem.id)).all())


def _totals(items) -> dict:
    return {m: round(sum((getattr(i, f"base_{m}_100g") or 0) * (i.amount_g or 0) / 100 for i in items), 1) for m in MACROS}


def saved_dict(sm: SavedMeal, items: list[SavedMealItem]) -> dict:
    return {"id": sm.id, "name": sm.name, "meal_type": sm.meal_type, "notes": sm.notes, "use_count": sm.use_count,
            "last_used_at": iso(sm.last_used_at), "created_at": iso(sm.created_at),
            "items": [i.model_dump(exclude={"saved_meal_id"}) for i in items], "totals": _totals(items)}


def _get(session: Session, saved_id: int) -> SavedMeal:
    sm = session.get(SavedMeal, saved_id)
    if not sm:
        raise NotFound(f"Pasto salvato {saved_id} non trovato")
    return sm


def get_saved(session: Session, saved_id: int) -> dict:
    return saved_dict(_get(session, saved_id), _items(session, saved_id))


def list_saved(session: Session) -> list[dict]:
    rows = session.exec(select(SavedMeal).order_by(SavedMeal.use_count.desc(), SavedMeal.name)).all()
    return [saved_dict(sm, _items(session, sm.id)) for sm in rows]


def _add_items(session: Session, saved_id: int, items: list[MealItemIn]):
    for it in items:
        item = SavedMealItem(saved_meal_id=saved_id, **it.model_dump(include=set(_ITEM_FIELDS)))
        service.normalize_unit(item)
        session.add(item)


def create_saved(session: Session, payload: SavedMealIn) -> dict:
    sm = SavedMeal(name=payload.name, meal_type=payload.meal_type, notes=payload.notes)
    session.add(sm)
    session.flush()
    _add_items(session, sm.id, payload.items)
    session.commit()
    return get_saved(session, sm.id)


def update_saved(session: Session, saved_id: int, changes: dict) -> dict:
    """Changes name, type, notes and/or replaces the items (only the fields present)."""
    sm = _get(session, saved_id)
    current = get_saved(session, saved_id)
    try:
        data = SavedMealIn(**{**{k: current[k] for k in ("name", "meal_type", "notes", "items")}, **changes})
    except ValidationError as e:
        raise ServiceError(f"Valori non validi: {e.errors()[0]['loc']} {e.errors()[0]['msg']}")
    sm.name, sm.meal_type, sm.notes = data.name, data.meal_type, data.notes
    session.add(sm)
    if "items" in changes:
        for it in _items(session, saved_id):
            session.delete(it)
        session.flush()
        _add_items(session, saved_id, data.items)
    session.commit()
    return get_saved(session, saved_id)


def delete_saved(session: Session, saved_id: int) -> dict:
    session.delete(_get(session, saved_id))
    session.commit()
    return {"deleted": saved_id}


def snapshot_saved(session: Session, saved_id: int) -> dict:
    sm = _get(session, saved_id)
    return {"meal": sm.model_dump(mode="json"), "items": [i.model_dump(mode="json") for i in _items(session, saved_id)]}


def restore_saved(session: Session, snap: dict) -> dict:
    sid = snap["meal"]["id"]
    if existing := session.get(SavedMeal, sid):
        session.delete(existing)
        session.flush()
    session.add(SavedMeal.model_validate(snap["meal"]))
    session.flush()
    for it in snap["items"]:
        session.add(SavedMealItem.model_validate(it))
    session.commit()
    return get_saved(session, sid)


def from_meal(session: Session, meal_id: int, name: str | None = None, meal_type: str | None = None) -> dict:
    """Saves a meal from the history as a saved meal (copies the items)."""
    meal = session.get(Meal, meal_id)
    if not meal:
        raise NotFound(f"Pasto {meal_id} non trovato")
    items = session.exec(select(MealItem).where(MealItem.meal_id == meal_id).order_by(MealItem.id)).all()
    default = f"{(meal.meal_type or 'Pasto').capitalize()} del {local(meal.eaten_at):%d/%m}"
    return create_saved(session, SavedMealIn(
        name=(name or "").strip() or default, meal_type=meal_type or meal.meal_type,
        items=[MealItemIn(**i.model_dump(include=set(_ITEM_FIELDS))) for i in items]))


# ---------- one-tap logging ----------

def _scaled(it: dict, factor: float) -> dict:
    if factor == 1:
        return it
    return {**it, "amount": round(it["amount"] * factor, 2), "amount_g": round(it["amount_g"] * factor, 2)}


def _log(session: Session, items: list[dict], where: ApplyIn, raw_text: str, saved_meal_id: int | None = None) -> dict:
    """Adds the items to the meal of that type on that day, or creates the meal. Also returns how to undo."""
    day_ = where.day or meal_day.now_local().date()
    at = meal_day.meal_datetime(where.meal_type, day_, where.time)
    return service.log_meal(session, MealIn(eaten_at=at, meal_type=where.meal_type, raw_text=raw_text, source="saved",
                                            saved_meal_id=saved_meal_id, items=[MealItemIn(**i) for i in items]))

def saved_items(session: Session, saved_id: int, factor: float = 1.0) -> list[dict]:
    return [_scaled(i.model_dump(include=set(_ITEM_FIELDS)), factor) for i in _items(session, saved_id)]


def apply_saved(session: Session, saved_id: int, where: ApplyIn) -> dict:
    sm = _get(session, saved_id)
    items = saved_items(session, saved_id, where.factor)
    if not items:
        raise ServiceError("Il pasto salvato non ha voci")
    out = _log(session, items, where, sm.name, saved_meal_id=sm.id)
    sm.use_count += 1
    sm.last_used_at = utcnow()
    session.add(sm)
    session.commit()
    return out


_GRAMS_PER_UNIT = re.compile(r"1\s*[^\d≈=]*?(?:≈|=|~)\s*([\d]+(?:[.,]\d+)?)\s*(mg|g)\b", re.IGNORECASE)


def grams_per_unit(c: CatalogItem) -> float | None:
    """Grams of a unit from the catalog notes, e.g. «1 capsula ≈ 1 g» → 1.0, «1 perla = 500 mg» → 0.5."""
    m = _GRAMS_PER_UNIT.search(c.notes or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return v / 1000 if m.group(2).lower() == "mg" else v


def catalog_item_entry(c: CatalogItem, amount: float | None = None) -> dict:
    """Meal item from a catalog item, with the fixed dose if the amount is not given."""
    amount = amount or c.default_amount
    unit = (c.default_unit or "g").strip()
    if not amount:
        if c.kind == "food" and unit == "g":
            amount = 100.0
        else:
            raise ServiceError(f"«{c.name}» non ha una dose fissa: indica la quantità")
    u = unit.casefold()
    if u == "g":
        grams = amount
    elif u == "mg":
        grams = amount / 1000
    elif u in ("mcg", "µg", "microgrammi"):
        grams = amount / 1_000_000
    elif u == "ml":
        grams = amount
    else:
        grams = amount * (grams_per_unit(c) or 0)
    return {"kind": c.kind, "source": "catalog", "ref_id": f"catalog:{c.id}", "name": c.name, "brand": None,
            "amount": amount, "unit": unit, "amount_g": round(grams, 4), "estimated_amount": False,
            "food_group": "integratore" if c.kind == "supplement" else c.food_group,
            **{f"base_{m}_100g": getattr(c, f"{m}_100g") or 0 for m in MACROS}}


def apply_catalog(session: Session, catalog_id: int, where: ApplyIn) -> dict:
    c = service.get_catalog_item(session, catalog_id)
    return _log(session, [catalog_item_entry(c, where.amount)], where, c.name)



def log_item(session: Session, item_id: int, where: ApplyIn) -> dict:
    """Logs a history item again, with its amount or the given one (in the same unit)."""
    it = service.get_meal_item(session, item_id)
    entry = it.model_dump(include=set(_ITEM_FIELDS))
    if where.amount and it.amount:
        entry = _scaled(entry, where.amount / it.amount)
    return _log(session, [entry], where, it.name)


_WEIGHT_UNITS = {"g", "mg", "mcg", "µg", "microgrammi", "ml"}


def item_to_catalog(session: Session, item_id: int, name: str | None = None) -> dict:
    """Copies a history item into the catalog (I miei pasti → Alimenti or Integratori): values per 100 g,
    amount as the usual serving; for pieces a note «1 pz ≈ 118 g», so they can be logged in pieces."""
    it = service.get_meal_item(session, item_id)
    unit = (it.unit or "g").strip()
    notes = f"1 {unit} ≈ {round(it.amount_g / it.amount, 3):g} g"         if unit.casefold() not in _WEIGHT_UNITS and it.amount and it.amount_g else ""
    return service.add_catalog_item(session, service.CatalogIn(
        name=(name or "").strip() or it.name, kind=it.kind, default_unit=unit, default_amount=it.amount or 0,
        food_group=it.food_group, notes=notes, **{f"{m}_100g": getattr(it, f"base_{m}_100g") or 0 for m in MACROS}))


def taken_today(session: Session) -> set[int]:
    """Catalog ids of the supplements already logged today."""
    today = datetime.now(config.LOCAL_TZ).date()
    lo, hi = service.day_bounds(today, today)
    rows = session.exec(select(MealItem.ref_id).join(Meal, Meal.id == MealItem.meal_id)
                        .where(Meal.eaten_at >= lo, Meal.eaten_at < hi, MealItem.kind == "supplement")).all()
    return {cid for r in rows if (cid := service.catalog_id(r))}
