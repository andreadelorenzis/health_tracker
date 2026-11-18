"""«I miei pasti»: pasti salvati e registrazione con un tocco di un pasto salvato o di una voce del catalogo.

Niente IA: le voci hanno già i valori per 100 g, registrare significa solo copiarle in un pasto. Se in quel giorno
c'è già un pasto dello stesso tipo, le voci si aggiungono a quello (es. l'integratore della colazione), altrimenti
si crea il pasto all'orario tipico (o a quello indicato).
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
        if v is not None and v not in meal_day.MEAL_TYPES:
            raise ValueError(f"tipo di pasto non valido: {v}")
        return v


class ApplyIn(BaseModel):
    """Dove registrare: giorno locale (default oggi), tipo di pasto, ora HH:MM facoltativa."""
    day: date | None = None
    meal_type: str
    time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    factor: float = Field(1.0, gt=0, le=10, description="Moltiplicatore delle quantità (pasti salvati)")
    amount: float | None = Field(None, gt=0, le=100000, description="Quantità (voci del catalogo); default la dose fissa")

    @field_validator("meal_type")
    @classmethod
    def _type(cls, v):
        if v not in meal_day.MEAL_TYPES:
            raise ValueError(f"tipo di pasto non valido: {v}")
        return v


# ---------- pasti salvati ----------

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
    """Cambia nome, tipo, note e/o sostituisce le voci (solo i campi presenti)."""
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
    """Salva un pasto dello storico come pasto salvato (copia le voci)."""
    meal = session.get(Meal, meal_id)
    if not meal:
        raise NotFound(f"Pasto {meal_id} non trovato")
    items = session.exec(select(MealItem).where(MealItem.meal_id == meal_id).order_by(MealItem.id)).all()
    default = f"{(meal.meal_type or 'Pasto').capitalize()} del {local(meal.eaten_at):%d/%m}"
    return create_saved(session, SavedMealIn(
        name=(name or "").strip() or default, meal_type=meal_type or meal.meal_type,
        items=[MealItemIn(**i.model_dump(include=set(_ITEM_FIELDS))) for i in items]))


# ---------- registrazione con un tocco ----------

def _scaled(it: dict, factor: float) -> dict:
    if factor == 1:
        return it
    return {**it, "amount": round(it["amount"] * factor, 2), "amount_g": round(it["amount_g"] * factor, 2)}


def _target_meal(session: Session, day_: date, meal_type: str) -> Meal | None:
    lo, hi = service.day_bounds(day_, day_)
    return session.exec(select(Meal).where(Meal.eaten_at >= lo, Meal.eaten_at < hi, Meal.meal_type == meal_type)
                        .order_by(Meal.eaten_at)).first()


def _log(session: Session, items: list[dict], where: ApplyIn, raw_text: str, saved_meal_id: int | None = None) -> dict:
    """Aggiunge le voci al pasto di quel tipo in quel giorno, o crea il pasto. Restituisce anche come annullare."""
    day_ = where.day or meal_day.now_local().date()
    existing = _target_meal(session, day_, where.meal_type)
    if existing:
        snap = service.meal_snapshot(session, existing.id)
        meal = service.add_meal_items(session, existing.id, [MealItemIn(**i) for i in items])
        return {"meal": meal, "created": False, "undo": {"kind": "restore_meal", "snapshot": snap}}
    at = meal_day.meal_datetime(where.meal_type, day_, where.time)
    meal = service.create_meal(session, MealIn(eaten_at=at, meal_type=where.meal_type, raw_text=raw_text,
                                               source="saved", saved_meal_id=saved_meal_id,
                                               items=[MealItemIn(**i) for i in items]))
    return {"meal": meal, "created": True, "undo": {"kind": "delete_meal", "id": meal["id"]}}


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
    """Grammi di una unità dalle note del catalogo, es. «1 capsula ≈ 1 g» → 1.0, «1 perla = 500 mg» → 0.5."""
    m = _GRAMS_PER_UNIT.search(c.notes or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return v / 1000 if m.group(2).lower() == "mg" else v


def catalog_item_entry(c: CatalogItem, amount: float | None = None) -> dict:
    """Voce di pasto da una voce del catalogo, con la dose fissa se la quantità non è indicata."""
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


def _today_items(session: Session, catalog_id: int) -> list[MealItem]:
    today = meal_day.now_local().date()
    lo, hi = service.day_bounds(today, today)
    return list(session.exec(select(MealItem).join(Meal, Meal.id == MealItem.meal_id)
                             .where(Meal.eaten_at >= lo, Meal.eaten_at < hi,
                                    MealItem.ref_id == f"catalog:{catalog_id}")
                             .order_by(MealItem.id)).all())


def set_today_dose(session: Session, catalog_id: int, amount: float) -> dict:
    """Imposta la dose totale di oggi di una voce del catalogo, nella sua unità: la prima voce di oggi prende
    la nuova dose, le altre si eliminano; 0 elimina tutto. Se oggi non c'è, la registra nel pasto dell'ora."""
    if amount < 0:
        raise ServiceError("La dose non può essere negativa")
    c = service.get_catalog_item(session, catalog_id)
    items = _today_items(session, catalog_id)
    if amount == 0:
        for it in items:
            service.delete_meal_item(session, it.id)
        return {"catalog_id": catalog_id, "amount": 0, "unit": c.default_unit}
    entry = catalog_item_entry(c, amount)
    if not items:
        _log(session, [entry], ApplyIn(meal_type=meal_day.guess_meal_type(meal_day.now_local())), c.name)
    else:
        for it in items[1:]:
            service.delete_meal_item(session, it.id)
        service.update_meal_item(session, items[0].id, amount_g=entry["amount_g"], amount=amount, unit=entry["unit"])
    return {"catalog_id": catalog_id, "amount": amount, "unit": entry["unit"]}


def taken_today(session: Session) -> set[int]:
    """Id del catalogo degli integratori già registrati oggi."""
    today = datetime.now(config.LOCAL_TZ).date()
    lo, hi = service.day_bounds(today, today)
    rows = session.exec(select(MealItem.ref_id).join(Meal, Meal.id == MealItem.meal_id)
                        .where(Meal.eaten_at >= lo, Meal.eaten_at < hi, MealItem.kind == "supplement")).all()
    return {cid for r in rows if (cid := service.catalog_id(r))}
