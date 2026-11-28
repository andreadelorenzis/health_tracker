"""Logica dei pasti e del catalogo personale, condivisa da route HTTP e tool dell'agente."""
from collections import defaultdict
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlmodel import Session, select

from .. import config
from ..errors import NotFound, ServiceError
from ..models import CatalogItem, Meal, MealItem
from ..timeutil import iso, local, to_utc_naive
from . import day as meal_day, groups

MACROS = ("calories", "protein", "carbs", "fat", "fiber")


# ---------- schemi di input ----------

class MealItemIn(BaseModel):
    kind: str = "food"
    source: str = "db"
    ref_id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    brand: str | None = None
    amount: float = Field(ge=0, le=100000)
    unit: str = "g"
    amount_g: float = Field(ge=0, le=10000)
    estimated_amount: bool = False
    food_group: str = ""
    base_calories_100g: float | None = Field(0, ge=0, le=1000)
    base_protein_100g: float | None = Field(0, ge=0, le=100)
    base_carbs_100g: float | None = Field(0, ge=0, le=100)
    base_fat_100g: float | None = Field(0, ge=0, le=100)
    base_fiber_100g: float | None = Field(0, ge=0, le=100)

    @model_validator(mode="after")
    def _group(self):
        self.food_group = groups.normalize(self.food_group, self.kind)
        return self


class MealIn(BaseModel):
    eaten_at: datetime | None = None         # senza fuso = ora locale
    meal_type: str | None = None
    raw_text: str = ""
    source: str = "dashboard"
    saved_meal_id: int | None = None
    items: list[MealItemIn] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def _legacy_type(self):
        at = self.eaten_at and (self.eaten_at.astimezone(config.LOCAL_TZ) if self.eaten_at.tzinfo else self.eaten_at)
        self.meal_type = meal_day.normalize_meal_type(self.meal_type, at)
        return self


class CatalogIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    aliases: str = ""
    kind: str = "supplement"
    default_unit: str = "g"
    default_amount: float = Field(0, ge=0, le=100000)
    food_group: str = ""
    calories_100g: float = Field(0, ge=0, le=1000)
    protein_100g: float = Field(0, ge=0, le=100)
    carbs_100g: float = Field(0, ge=0, le=100)
    fat_100g: float = Field(0, ge=0, le=100)
    fiber_100g: float = Field(0, ge=0, le=100)
    notes: str = ""

    @field_validator("name", "aliases", "default_unit", "notes", mode="before")
    @classmethod
    def _strip(cls, v):
        # «L-teanina » e «L-teanina» sarebbero due integratori diversi nelle analisi
        return v.strip() if isinstance(v, str) else v

    @field_validator("kind")
    @classmethod
    def _kind(cls, v):
        if v not in ("food", "supplement"):
            raise ValueError("kind deve essere 'food' o 'supplement'")
        return v

    @model_validator(mode="after")
    def _group(self):
        self.food_group = groups.normalize(self.food_group, self.kind)
        return self


# ---------- pasti ----------

def _totals(items) -> dict:
    return {m: round(sum(getattr(i, m) or 0 for i in items), 1) for m in MACROS}


def meal_dict(meal: Meal, items: list[MealItem]) -> dict:
    return {
        "id": meal.id, "eaten_at": iso(meal.eaten_at), "local_time": local(meal.eaten_at).isoformat(),
        "meal_type": meal.meal_type, "raw_text": meal.raw_text, "source": meal.source,
        "items": [i.model_dump(exclude={"meal_id"}) for i in items],
        "totals": _totals(items),
    }


def _apply_finals(item: MealItem):
    """I valori finali li ricalcola il server: non ci fidiamo dei conti del modello."""
    for m in MACROS:
        base = getattr(item, f"base_{m}_100g") or 0
        setattr(item, f"base_{m}_100g", base)
        setattr(item, m, round(base * item.amount_g / 100, 2))


def normalize_unit(item) -> None:
    """Un alimento contato a pezzi («1 banana») non può essere «1 g» se i grammi stimati sono 118: è «1 pz».
    Rete di sicurezza per quando il modello sbaglia l'unità; vale per MealItem e per i dict delle bozze."""
    get = (lambda k: item.get(k)) if isinstance(item, dict) else (lambda k: getattr(item, k))
    if (get("kind") or "food") != "food" or get("unit") != "g" or not get("estimated_amount"):
        return
    amount, grams = get("amount") or 0, get("amount_g") or 0
    if 0 < amount <= 20 and abs(amount - grams) > 0.5:
        if isinstance(item, dict):
            item["unit"] = "pz"
        else:
            item.unit = "pz"


def _build_item(meal_id: int, it: MealItemIn) -> MealItem:
    item = MealItem(meal_id=meal_id, **it.model_dump())
    normalize_unit(item)
    _apply_finals(item)
    return item


def _items(session: Session, meal_id: int) -> list[MealItem]:
    return list(session.exec(select(MealItem).where(MealItem.meal_id == meal_id).order_by(MealItem.id)).all())


def get_meal(session: Session, meal_id: int) -> dict:
    meal = session.get(Meal, meal_id)
    if not meal:
        raise NotFound(f"Pasto {meal_id} non trovato")
    return meal_dict(meal, _items(session, meal_id))


def create_meal(session: Session, payload: MealIn) -> dict:
    eaten = to_utc_naive(payload.eaten_at) if payload.eaten_at else to_utc_naive(datetime.now(config.LOCAL_TZ))
    meal = Meal(eaten_at=eaten, meal_type=payload.meal_type, raw_text=payload.raw_text.strip(),
                source=payload.source, saved_meal_id=payload.saved_meal_id)
    session.add(meal)
    session.flush()
    for it in payload.items:
        session.add(_build_item(meal.id, it))
    session.commit()
    return get_meal(session, meal.id)


def target_meal(session: Session, day_: date, meal_type: str) -> Meal | None:
    """Il primo pasto di quel tipo in quel giorno locale."""
    lo, hi = day_bounds(day_, day_)
    return session.exec(select(Meal).where(Meal.eaten_at >= lo, Meal.eaten_at < hi, Meal.meal_type == meal_type)
                        .order_by(Meal.eaten_at)).first()


def log_meal(session: Session, payload: MealIn) -> dict:
    """Aggiunge le voci al pasto dello stesso tipo nello stesso giorno, che tiene il suo orario, o crea il pasto.
    Restituisce {meal, created, undo}."""
    at = payload.eaten_at or datetime.now(config.LOCAL_TZ)
    existing = target_meal(session, (local(at) if at.tzinfo else at).date(), payload.meal_type) if payload.meal_type else None
    if not existing:
        meal = create_meal(session, payload)
        return {"meal": meal, "created": True, "undo": {"kind": "delete_meal", "id": meal["id"]}}
    snap = meal_snapshot(session, existing.id)
    if text := payload.raw_text.strip():
        existing.raw_text = "\n".join(t for t in (existing.raw_text, text) if t)
        session.add(existing)
    return {"meal": add_meal_items(session, existing.id, payload.items), "created": False,
            "undo": {"kind": "restore_meal", "snapshot": snap}}


def update_meal(session: Session, meal_id: int, eaten_at: datetime | None = None,
                meal_type: str | None = None) -> dict:
    meal = session.get(Meal, meal_id)
    if not meal:
        raise NotFound(f"Pasto {meal_id} non trovato")
    if eaten_at is not None:
        meal.eaten_at = to_utc_naive(eaten_at)
    if meal_type is not None:
        meal.meal_type = meal_day.normalize_meal_type(meal_type, local(meal.eaten_at)) or None
    session.add(meal)
    session.commit()
    return get_meal(session, meal_id)


def delete_meal(session: Session, meal_id: int) -> dict:
    meal = session.get(Meal, meal_id)
    if not meal:
        raise NotFound(f"Pasto {meal_id} non trovato")
    session.delete(meal)
    session.commit()
    return {"deleted": meal_id}


def add_meal_items(session: Session, meal_id: int, items: list[MealItemIn]) -> dict:
    if not session.get(Meal, meal_id):
        raise NotFound(f"Pasto {meal_id} non trovato")
    for it in items:
        session.add(_build_item(meal_id, it))
    session.commit()
    return get_meal(session, meal_id)


def get_meal_item(session: Session, item_id: int) -> MealItem:
    item = session.get(MealItem, item_id)
    if not item:
        raise NotFound(f"Voce {item_id} non trovata")
    return item


class Per100(BaseModel):
    """Valori per 100 g di una voce, da correggere a mano (es. fibre mancanti nel DB). Tutti facoltativi."""
    base_calories_100g: float | None = Field(None, ge=0, le=950, description="kcal per 100 g")
    base_protein_100g: float | None = Field(None, ge=0, le=100, description="Proteine g per 100 g")
    base_carbs_100g: float | None = Field(None, ge=0, le=100, description="Carboidrati g per 100 g")
    base_fat_100g: float | None = Field(None, ge=0, le=100, description="Grassi g per 100 g")
    base_fiber_100g: float | None = Field(None, ge=0, le=100, description="Fibre g per 100 g")

    def values(self) -> dict:
        return {k: v for k, v in self.model_dump().items() if v is not None}


def grams_override(item, amount_g, amount, unit):
    """Solo i grammi indicati («erano 200 g»): una voce in g, o un alimento a pezzi, diventa «200 g».
    Restituisce (amount, unit) da applicare; per le altre unità (capsule, mg…) non cambia nulla."""
    if amount_g is not None and amount is None and unit is None and \
            (item.unit == "g" or (item.kind == "food" and item.unit == "pz")):
        return amount_g, "g"
    return amount, unit


def scaled_grams(item, amount: float) -> float | None:
    """Grammi per una nuova quantità nella stessa unità: «2 pz» di una voce da «1 pz (≈25 g)» sono 50 g."""
    if item.unit == "g":
        return amount
    if item.unit == "mg":
        return amount / 1000
    if item.amount and item.amount_g:
        return min(round(item.amount_g / item.amount * amount, 2), 10000)
    return None


def update_meal_item(session: Session, item_id: int, amount_g: float | None = None,
                     amount: float | None = None, unit: str | None = None, per100: dict | None = None,
                     name: str | None = None) -> dict:
    """Corregge nome, quantità e/o valori per 100 g di una voce; i valori finali si ricalcolano."""
    item = get_meal_item(session, item_id)
    if name is not None:
        name = " ".join(name.split())
        if not name:
            raise ServiceError("Il nome non può essere vuoto")
        if len(name) > 200:
            raise ServiceError("Nome troppo lungo (max 200 caratteri)")
        item.name = name
    if per100:
        merged = {m: per100.get(f"base_{m}_100g", getattr(item, f"base_{m}_100g") or 0) for m in MACROS}
        if merged["protein"] + merged["carbs"] + merged["fat"] > 105:
            raise ServiceError("Proteine, carboidrati e grassi superano 100 g su 100 g")
        for k, v in per100.items():
            setattr(item, k, v)
    amount, unit = grams_override(item, amount_g, amount, unit)
    if amount_g is not None:
        item.amount_g = amount_g
        item.estimated_amount = False
    elif amount is not None and unit in (None, item.unit) and (g := scaled_grams(item, amount)) is not None:
        item.amount_g = g                        # stessa unità: i grammi seguono la quantità
    if amount is not None:
        item.amount = amount
    if unit is not None:
        item.unit = unit
    _apply_finals(item)
    session.add(item)
    session.commit()
    return get_meal(session, item.meal_id)


def delete_meal_item(session: Session, item_id: int) -> dict:
    """Elimina una voce; se era l'ultima elimina anche il pasto."""
    item = get_meal_item(session, item_id)
    meal_id = item.meal_id
    session.delete(item)
    session.commit()
    if not _items(session, meal_id):
        delete_meal(session, meal_id)
        return {"deleted_item": item_id, "deleted_meal": meal_id}
    return get_meal(session, meal_id)


def move_meal_item(session: Session, item_id: int, meal_id: int) -> dict:
    """Sposta una voce in un altro pasto; se il pasto di partenza resta vuoto lo elimina."""
    item = get_meal_item(session, item_id)
    if not session.get(Meal, meal_id):
        raise NotFound(f"Pasto {meal_id} non trovato")
    src = item.meal_id
    if src == meal_id:
        return {"moved": item_id, "meal": get_meal(session, meal_id), "deleted_meal": None}
    item.meal_id = meal_id
    session.add(item)
    session.commit()
    gone = None
    if not _items(session, src):
        delete_meal(session, src)
        gone = src
    return {"moved": item_id, "meal": get_meal(session, meal_id), "deleted_meal": gone}


def meal_snapshot(session: Session, meal_id: int) -> dict:
    """Copia completa (pasto + voci) per poter annullare una modifica."""
    meal = session.get(Meal, meal_id)
    if not meal:
        raise NotFound(f"Pasto {meal_id} non trovato")
    return {"meal": meal.model_dump(mode="json"),
            "items": [i.model_dump(mode="json") for i in _items(session, meal_id)]}


def restore_meal(session: Session, snap: dict) -> dict:
    """Riporta il pasto esattamente com'era nello snapshot (stessi id)."""
    meal_id = snap["meal"]["id"]
    if existing := session.get(Meal, meal_id):
        session.delete(existing)
        session.flush()
    session.add(Meal.model_validate(snap["meal"]))
    session.flush()
    for it in snap["items"]:
        session.add(MealItem.model_validate(it))
    session.commit()
    return get_meal(session, meal_id)


def day_bounds(start: date | None, end: date | None):
    """Giorni locali -> limiti UTC naive."""
    lo = to_utc_naive(datetime.combine(start, datetime.min.time())) if start else None
    hi = to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time())) if end else None
    return lo, hi


def load_meals(session: Session, start: date | None, end: date | None, limit: int | None = None):
    lo, hi = day_bounds(start, end)
    q = select(Meal).order_by(Meal.eaten_at.desc())
    if lo:
        q = q.where(Meal.eaten_at >= lo)
    if hi:
        q = q.where(Meal.eaten_at < hi)
    if limit:
        q = q.limit(limit)
    meals = session.exec(q).all()
    by_meal = defaultdict(list)
    if meals:
        for i in session.exec(select(MealItem).where(MealItem.meal_id.in_([m.id for m in meals]))
                              .order_by(MealItem.id)).all():
            by_meal[i.meal_id].append(i)
    return meals, by_meal


def list_meals(session: Session, start: date | None = None, end: date | None = None,
               limit: int | None = 300) -> list[dict]:
    meals, by_meal = load_meals(session, start, end, limit)
    return [meal_dict(m, by_meal[m.id]) for m in meals]


def meals_daily(session: Session, days: int = 30) -> list[dict]:
    """Totali per giorno (locale), inclusi i giorni vuoti, più gli integratori presi."""
    today = datetime.now(config.LOCAL_TZ).date()
    first = today - timedelta(days=days - 1)
    meals, by_meal = load_meals(session, first, today)
    agg = {first + timedelta(days=n): {"meals": 0, **{m: 0.0 for m in MACROS}, "supp": defaultdict(float), "names": {}}
           for n in range(days)}
    for meal in meals:
        d = agg.get(local(meal.eaten_at).date())
        if d is None:
            continue
        d["meals"] += 1
        for i in by_meal[meal.id]:
            for m in MACROS:
                d[m] += getattr(i, m) or 0
            if i.kind == "supplement":
                key, name = supplement_key(i)
                d["supp"][key] += i.amount
                d["names"].setdefault(key, name)
    ids = {cid for d in agg.values() for (k, _u) in d["supp"] if (cid := catalog_id(k))}
    catalog_names = {c.id: c.name for c in session.exec(select(CatalogItem).where(CatalogItem.id.in_(ids)))} if ids else {}
    out = []
    for day, d in agg.items():
        supp, names = d.pop("supp"), d.pop("names")
        names = {k: catalog_names.get(catalog_id(k[0]), n) for k, n in names.items()}
        out.append({"date": day.isoformat(), **{k: (round(v, 1) if k in MACROS else v) for k, v in d.items()},
                    "supplements": [{"name": names[k], "unit": k[1], "amount": round(a, 2),
                                     "catalog_id": catalog_id(k[0])} for k, a in supp.items()]})
    return out


def catalog_id(ref_id: str | None) -> int | None:
    if ref_id and ref_id.startswith("catalog:") and ref_id[8:].isdigit():
        return int(ref_id[8:])
    return None


def supplement_key(i) -> tuple[tuple, str]:
    """Chiave di raggruppamento di un integratore: la voce del catalogo quando c'è (il nome può variare),
    altrimenti il nome; sempre con l'unità, che non si somma tra unità diverse."""
    cid = catalog_id(i.ref_id) if i.source == "catalog" else None
    return ((f"catalog:{cid}" if cid else i.name.strip().casefold()), i.unit), i.name.strip()


# ---------- catalogo personale ----------

def list_catalog(session: Session) -> list[dict]:
    items = session.exec(select(CatalogItem).order_by(CatalogItem.kind.desc(), CatalogItem.name)).all()
    return [i.model_dump() for i in items]


def get_catalog_item(session: Session, item_id: int) -> CatalogItem:
    item = session.get(CatalogItem, item_id)
    if not item:
        raise NotFound(f"Voce di catalogo {item_id} non trovata")
    return item


def _check_unique_name(session: Session, name: str, kind: str, exclude_id: int | None = None):
    """Due voci con lo stesso nome dividerebbero le analisi (es. la costanza di un integratore) in due."""
    for other in session.exec(select(CatalogItem).where(CatalogItem.kind == kind)).all():
        if other.id != exclude_id and other.name.strip().casefold() == name.strip().casefold():
            raise ServiceError(f"«{other.name}» c'è già nel catalogo: modifica quella voce")


def add_catalog_item(session: Session, payload: CatalogIn) -> dict:
    _check_unique_name(session, payload.name, payload.kind)
    item = CatalogItem(**payload.model_dump())
    session.add(item)
    session.commit()
    session.refresh(item)
    return item.model_dump()


def update_catalog_item(session: Session, item_id: int, changes: dict) -> dict:
    item = get_catalog_item(session, item_id)
    try:
        data = CatalogIn(**{**item.model_dump(exclude={"id"}), **changes})   # rivalida tutto
    except ValidationError as e:
        raise ServiceError(f"Valori non validi: {e.errors()[0]['loc']} {e.errors()[0]['msg']}")
    _check_unique_name(session, data.name, data.kind, exclude_id=item_id)
    for k, v in data.model_dump().items():
        setattr(item, k, v)
    session.add(item)
    session.commit()
    session.refresh(item)
    return item.model_dump()


def delete_catalog_item(session: Session, item_id: int) -> dict:
    session.delete(get_catalog_item(session, item_id))
    session.commit()
    return {"deleted": item_id}


def restore_catalog_item(session: Session, snap: dict) -> dict:
    if existing := session.get(CatalogItem, snap["id"]):
        session.delete(existing)
        session.flush()
    item = CatalogItem.model_validate(snap)
    session.add(item)
    session.commit()
    return item.model_dump()
