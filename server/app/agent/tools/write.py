"""Write tools: each has a preview (confirmation card) and returns how to undo it.

Rules: a single record per call, no bulk operations, Pydantic validation with limits.
"""
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field, model_validator
from sqlmodel import Session

from ... import activities
from ...activities import ExerciseType, ManualActivityIn
from ...food import day as meal_day
from ...food import lookup
from ...food import service as meals
from ...food.lookup import ItemRef
from ...food.service import CatalogIn, MealIn, MealItemIn
from ...healthdata import service as health
from ...healthdata.models import SleepSession
from ...models import Meal
from ...timeutil import local, to_utc_naive
from .registry import Preview, ToolError, WriteResult, tool

MealType = Literal["colazione", "spuntino mattina", "pranzo", "spuntino pomeriggio", "cena", "spuntino sera"]


# ---------- formatting for previews ----------

def _dt(d: datetime | None) -> str:
    """Datetime input from the user/model (without timezone = local time)."""
    if d is None:
        return "adesso"
    return local(to_utc_naive(d)).strftime("%d/%m/%Y %H:%M")


def _utc_dt(d: datetime) -> str:
    """Naive UTC datetime as in the DB."""
    return local(d).strftime("%d/%m/%Y %H:%M")


def _item_line(i) -> str:
    g = lambda k: i[k] if isinstance(i, dict) else getattr(i, k)
    amount = f"{g('amount'):g} {g('unit')}"
    if g("unit") != "g" and g("amount_g"):
        amount += f" ({g('amount_g'):g} g)"
    kcal = (g("base_calories_100g") or 0) * (g("amount_g") or 0) / 100
    # «stimato» only for foods not found (values from the AI); a wrong amount the user sees by themselves
    src = i.get("source") if isinstance(i, dict) else getattr(i, "source", None)
    est = " · stimato" if src == "ai" else ""
    brand = f" · {g('brand')}" if g("brand") else ""
    return f"{g('name')}{brand} — {amount}{est} · {kcal:.0f} kcal"


def _meal_title(m: dict) -> str:
    return f"{m['meal_type'] or 'pasto'} del {_utc_dt(datetime.fromisoformat(m['eaten_at'].replace('Z', '')))}"


def _activity_line(a: dict) -> str:
    parts = [a["exercise_type"], _utc_dt(datetime.fromisoformat(a["start_time"].replace("Z", "")))]
    if a.get("distance_m"):
        parts.append(f"{a['distance_m'] / 1000:.2f} km")
    if a.get("duration_s"):
        parts.append(f"{a['duration_s'] / 60:.0f} min")
    if a.get("title"):
        parts.append(f"«{a['title']}»")
    return " · ".join(parts)


ITEMS_DESC = ("Le voci del pasto: da analyze_meal_text (passale così come sono, correggendo solo le quantità se "
              "serve) oppure scelte tu tra i risultati di search_food (ref_id e nome del risultato) con le quantità. "
              "I valori per 100 g li prende il server dal risultato indicato")
Items = Annotated[list[ItemRef], BeforeValidator(lookup.parse_json_list)]


def _items(session: Session, refs: list[ItemRef]) -> list[dict]:
    """The given items, with name, brand and values per 100 g taken from the original result."""
    try:
        return lookup.resolve(session, refs)
    except ValueError as e:
        raise ToolError(str(e)) from e


# ---------- meals ----------

class LogMealIn(BaseModel):
    items: Items = Field(min_length=1, max_length=30, description=ITEMS_DESC)
    eaten_at: datetime | None = Field(None, description="Quando, ora locale ISO (YYYY-MM-DDTHH:MM). Default adesso")
    meal_type: MealType | None = None


def _preview_log_meal(session: Session, a: LogMealIn, emit) -> Preview:
    items = _items(session, a.items)
    kcal = sum((i["base_calories_100g"] or 0) * i["amount_g"] / 100 for i in items)
    return Preview(title=f"Registra {a.meal_type or 'un pasto'} ({_dt(a.eaten_at)}) · {kcal:.0f} kcal",
                   details=[_item_line(i) for i in items], args={"items": items})


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_log_meal)
def log_meal(session: Session, a: LogMealIn, frozen: dict):
    """Logs a new meal with the given items. To get the items from a description use
    analyze_meal_text first; alternatively look them up with search_food. The user sees the preview and confirms."""
    out = meals.log_meal(session, MealIn(eaten_at=a.eaten_at, meal_type=a.meal_type,
                                         raw_text=lookup.describe(frozen["items"]),
                                         source="assistant", items=frozen["items"]))
    return WriteResult(out["meal"], out["undo"])


class DayMealIn(BaseModel):
    meal_type: MealType
    items: Items = Field(min_length=1, max_length=30, description=ITEMS_DESC)
    time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
                             description="Ora locale HH:MM, solo se l'utente la dice")


class LogDayMealsIn(BaseModel):
    day: date | None = Field(None, description="Giorno locale YYYY-MM-DD. Default oggi")
    meals: list[DayMealIn] = Field(min_length=1, max_length=8)


def _day_meal_at(day: date | None, m: DayMealIn) -> datetime:
    return meal_day.meal_datetime(m.meal_type, day, m.time)


def _preview_log_day_meals(session: Session, a: LogDayMealsIn, emit) -> Preview:
    details, frozen, total = [], [], 0.0
    for m in a.meals:
        items = _items(session, m.items)
        at = _day_meal_at(a.day, m)
        kcal = sum((i["base_calories_100g"] or 0) * i["amount_g"] / 100 for i in items)
        total += kcal
        details.append(f"{m.meal_type.capitalize()} · {at:%H:%M} · {kcal:.0f} kcal")
        details += [f"   {_item_line(i)}" for i in items]
        frozen.append({"meal_type": m.meal_type, "eaten_at": at.isoformat(), "text": lookup.describe(items),
                       "items": items})
    day = _day_meal_at(a.day, a.meals[0])
    return Preview(title=f"Registra {len(a.meals)} pasti del {day:%d/%m/%Y} · {total:.0f} kcal",
                   details=details, args={"meals": frozen})


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_log_day_meals)
def log_day_meals(session: Session, a: LogDayMealsIn, frozen: dict):
    """Logs all the meals of a day at once (breakfast, lunch, dinner and the three snacks...): one element
    of `meals` per meal, with its type and items (analyze_meal_text on each meal, or search_food). If that
    day already has a meal of the same type, the items are added to it. Use it instead of several log_meal when
    the user tells several meals together. A single preview to confirm."""
    done = [meals.log_meal(session, MealIn(eaten_at=datetime.fromisoformat(m["eaten_at"]), meal_type=m["meal_type"],
                                           raw_text=m["text"], source="assistant", items=m["items"]))
            for m in frozen["meals"]]
    return WriteResult({"meals": [d["meal"] for d in done]}, {"kind": "many", "steps": [d["undo"] for d in done]})


class AddToMealIn(BaseModel):
    meal_id: int
    items: Items = Field(min_length=1, max_length=30, description=ITEMS_DESC)


def _preview_add_to_meal(session: Session, a: AddToMealIn, emit) -> Preview:
    m = meals.get_meal(session, a.meal_id)
    items = _items(session, a.items)
    return Preview(title=f"Aggiungi {len(items)} voci al {_meal_title(m)}",
                   details=[f"+ {_item_line(i)}" for i in items], args={"items": items})


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_add_to_meal)
def add_to_meal(session: Session, a: AddToMealIn, frozen: dict):
    """Adds foods or supplements to an existing meal: items from analyze_meal_text or chosen with search_food."""
    snap = meals.meal_snapshot(session, a.meal_id)
    m = meals.add_meal_items(session, a.meal_id, [MealItemIn(**i) for i in frozen["items"]])
    return WriteResult(m, {"kind": "restore_meal", "snapshot": snap})


class UpdateMealIn(BaseModel):
    meal_id: int
    eaten_at: datetime | None = Field(None, description="Nuova data/ora, ora locale ISO")
    meal_type: MealType | None = None

    @model_validator(mode="after")
    def _something(self):
        if self.eaten_at is None and self.meal_type is None:
            raise ValueError("indica almeno eaten_at o meal_type")
        return self


def _preview_update_meal(session: Session, a: UpdateMealIn, emit) -> Preview:
    m = meals.get_meal(session, a.meal_id)
    lines = []
    if a.eaten_at:
        lines.append(f"Data/ora: {_utc_dt(datetime.fromisoformat(m['eaten_at'].replace('Z', '')))} → {_dt(a.eaten_at)}")
    if a.meal_type:
        lines.append(f"Tipo: {m['meal_type'] or '—'} → {a.meal_type}")
    return Preview(title=f"Modifica il {_meal_title(m)}", details=lines)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_update_meal)
def update_meal(session: Session, a: UpdateMealIn, frozen: dict):
    """Changes date/time or type (colazione, spuntino mattina, pranzo, spuntino pomeriggio, cena, spuntino sera) of a meal."""
    snap = meals.meal_snapshot(session, a.meal_id)
    return WriteResult(meals.update_meal(session, a.meal_id, a.eaten_at, a.meal_type),
                       {"kind": "restore_meal", "snapshot": snap})


class UpdateItemIn(meals.Per100):
    item_id: int = Field(description="Id della voce del pasto (da list_meals)")
    amount_g: float | None = Field(None, ge=0, le=5000, description="Nuovi grammi")
    amount: float | None = Field(None, ge=0, le=100000, description="Nuova quantità nell'unità della voce")
    unit: str | None = None
    name: str | None = Field(None, min_length=1, max_length=200,
                             description="Nuovo nome della voce, es. «Fettine di manzo magre» invece del nome del DB")

    @model_validator(mode="after")
    def _something(self):
        if self.amount_g is None and self.amount is None and not self.per100() and not (self.name or "").strip():
            raise ValueError("indica name, amount_g, amount o almeno un valore per 100 g")
        return self

    def per100(self) -> dict:
        return meals.Per100.model_validate(self.model_dump(include=set(meals.Per100.model_fields))).values()


_LABELS = {"calories": "kcal", "protein": "P", "carbs": "C", "fat": "G", "fiber": "fibre"}


def _per100_line(i) -> str:
    return " · ".join(f"{_LABELS[m]} {(getattr(i, f'base_{m}_100g') or 0):g}" for m in _LABELS)


def _preview_update_item(session: Session, a: UpdateItemIn, emit) -> Preview:
    item = meals.get_meal_item(session, a.item_id)
    amount, unit = meals.grams_override(item, a.amount_g, a.amount, a.unit)
    after = item.model_copy(update={k: v for k, v in
                                    {"name": " ".join(a.name.split()) if a.name else None,
                                     "amount_g": a.amount_g, "amount": amount, "unit": unit,
                                     "estimated_amount": False if a.amount_g is not None else item.estimated_amount,
                                     **a.per100()}.items()
                                    if v is not None})
    # two parallel lists: row n of «Prima» matches row n of «Dopo»
    before, after_ = [_item_line(item)], [_item_line(after)]
    if a.per100():
        before.append(f"Per 100 g: {_per100_line(item)}")
        after_.append(f"Per 100 g: {_per100_line(after)}")
    details = [{"label": "Prima", "items": before}, {"label": "Dopo", "items": after_}]
    m = meals.get_meal(session, item.meal_id)
    return Preview(title=f"Modifica «{item.name}» nel {_meal_title(m)}", details=details)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_update_item)
def update_meal_item(session: Session, a: UpdateItemIn, frozen: dict):
    """Corrects an item of a meal: the name (rename it), the amount and/or the values per 100 g (kcal, protein,
    carbs, fat, fiber), e.g. missing fiber or wrong DB values. Pass only the values to
    change: the others stay. The correction applies only to this item (it does not touch the catalog or other meals).
    Totals are recomputed."""
    item = meals.get_meal_item(session, a.item_id)
    snap = meals.meal_snapshot(session, item.meal_id)
    return WriteResult(meals.update_meal_item(session, a.item_id, a.amount_g, a.amount, a.unit, a.per100(),
                                              name=a.name),
                       {"kind": "restore_meal", "snapshot": snap})


class ItemIdIn(BaseModel):
    item_id: int = Field(description="Id della voce del pasto (da list_meals)")


def _preview_delete_item(session: Session, a: ItemIdIn, emit) -> Preview:
    item = meals.get_meal_item(session, a.item_id)
    m = meals.get_meal(session, item.meal_id)
    last = len(m["items"]) == 1
    return Preview(title=f"Elimina «{item.name}» dal {_meal_title(m)}",
                   details=[_item_line(item)] + (["È l'unica voce: verrà eliminato anche il pasto"] if last else []))


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_delete_item)
def delete_meal_item(session: Session, a: ItemIdIn, frozen: dict):
    """Deletes an item from a meal (if it is the last one, deletes the meal)."""
    item = meals.get_meal_item(session, a.item_id)
    snap = meals.meal_snapshot(session, item.meal_id)
    return WriteResult(meals.delete_meal_item(session, a.item_id), {"kind": "restore_meal", "snapshot": snap})


class MoveItemIn(BaseModel):
    item_id: int = Field(description="Id della voce da spostare (da list_meals)")
    meal_id: int = Field(description="Id del pasto di destinazione")


def _preview_move_item(session: Session, a: MoveItemIn, emit) -> Preview:
    item = meals.get_meal_item(session, a.item_id)
    src, dst = meals.get_meal(session, item.meal_id), meals.get_meal(session, a.meal_id)
    last = len(src["items"]) == 1
    return Preview(title=f"Sposta «{item.name}» dal {_meal_title(src)} al {_meal_title(dst)}",
                   details=[_item_line(item)] + (["Era l'unica voce: il pasto di partenza verrà eliminato"] if last else []))


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_move_item)
def move_meal_item(session: Session, a: MoveItemIn, frozen: dict):
    """Moves an item from one meal to another (e.g. logged at lunch but eaten at dinner)."""
    item = meals.get_meal_item(session, a.item_id)
    steps = [{"kind": "restore_meal", "snapshot": meals.meal_snapshot(session, item.meal_id)},
             {"kind": "restore_meal", "snapshot": meals.meal_snapshot(session, a.meal_id)}]
    return WriteResult(meals.move_meal_item(session, a.item_id, a.meal_id), {"kind": "many", "steps": steps})


class MealIdIn(BaseModel):
    meal_id: int


def _preview_delete_meal(session: Session, a: MealIdIn, emit) -> Preview:
    m = meals.get_meal(session, a.meal_id)
    return Preview(title=f"Elimina il {_meal_title(m)} · {m['totals']['calories']:.0f} kcal",
                   details=[_item_line(i) for i in m["items"]])


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_delete_meal)
def delete_meal(session: Session, a: MealIdIn, frozen: dict):
    """Deletes a meal with all its items."""
    snap = meals.meal_snapshot(session, a.meal_id)
    return WriteResult(meals.delete_meal(session, a.meal_id), {"kind": "restore_meal", "snapshot": snap})


# ---------- personal catalog ----------

def _catalog_lines(c: dict) -> list[str]:
    macro = ", ".join(f"{k} {c[f'{k}_100g']:g}" for k in ("calories", "protein", "carbs", "fat", "fiber")
                      if c.get(f"{k}_100g"))
    dose = f" · dose fissa: {c['default_amount']:g} {c['default_unit']}" if c.get("default_amount") else ""
    return [f"Tipo: {c['kind']} · unità: {c['default_unit']}{dose}", f"Per 100 g: {macro or 'nessun valore'}"] + \
        ([f"Alias: {c['aliases']}"] if c.get("aliases") else []) + ([f"Note: {c['notes']}"] if c.get("notes") else [])


def _preview_add_catalog(session: Session, a: CatalogIn, emit) -> Preview:
    return Preview(title=f"Aggiungi «{a.name}» al catalogo personale", details=_catalog_lines(a.model_dump()))


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_add_catalog)
def add_catalog_item(session: Session, a: CatalogIn, frozen: dict):
    """Adds a supplement or a usual food to the personal catalog (values per 100 g;
    kind 'supplement' or 'food'; notes for conversions, e.g. '1 capsula ≈ 1 g')."""
    item = meals.add_catalog_item(session, a)
    return WriteResult(item, {"kind": "delete_catalog", "id": item["id"]})


class UpdateCatalogIn(BaseModel):
    item_id: int
    name: str | None = Field(None, min_length=1, max_length=200)
    aliases: str | None = None
    kind: Literal["food", "supplement"] | None = None
    default_unit: str | None = None
    default_amount: float | None = Field(None, ge=0, le=100000, description="Dose fissa (integratori)")
    calories_100g: float | None = Field(None, ge=0, le=1000)
    protein_100g: float | None = Field(None, ge=0, le=100)
    carbs_100g: float | None = Field(None, ge=0, le=100)
    fat_100g: float | None = Field(None, ge=0, le=100)
    fiber_100g: float | None = Field(None, ge=0, le=100)
    notes: str | None = None

    def changes(self) -> dict:
        return self.model_dump(exclude={"item_id"}, exclude_none=True)


def _preview_update_catalog(session: Session, a: UpdateCatalogIn, emit) -> Preview:
    item = meals.get_catalog_item(session, a.item_id)
    if not a.changes():
        raise ToolError("Nessun campo da modificare")
    return Preview(title=f"Modifica «{item.name}» nel catalogo",
                   details=[f"{k}: {getattr(item, k)!r} → {v!r}" for k, v in a.changes().items()])


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_update_catalog)
def update_catalog_item(session: Session, a: UpdateCatalogIn, frozen: dict):
    """Edits the fields of a personal catalog item (only those given)."""
    snap = meals.get_catalog_item(session, a.item_id).model_dump()
    return WriteResult(meals.update_catalog_item(session, a.item_id, a.changes()),
                       {"kind": "restore_catalog", "snapshot": snap})


class CatalogIdIn(BaseModel):
    item_id: int


def _preview_delete_catalog(session: Session, a: CatalogIdIn, emit) -> Preview:
    item = meals.get_catalog_item(session, a.item_id).model_dump()
    return Preview(title=f"Elimina «{item['name']}» dal catalogo", details=_catalog_lines(item))


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_delete_catalog)
def delete_catalog_item(session: Session, a: CatalogIdIn, frozen: dict):
    """Deletes an item from the personal catalog (meals already saved do not change)."""
    snap = meals.get_catalog_item(session, a.item_id).model_dump()
    return WriteResult(meals.delete_catalog_item(session, a.item_id), {"kind": "restore_catalog", "snapshot": snap})


# ---------- activities ----------

def _preview_add_activity(session: Session, a: ManualActivityIn, emit) -> Preview:
    lines = [f"Inizio: {_dt(a.start_time)}", f"Durata: {a.duration_s / 60:.0f} min"]
    if a.distance_m:
        lines.append(f"Distanza: {a.distance_m / 1000:.2f} km")
    if a.calories:
        lines.append(f"Calorie: {a.calories:.0f}")
    if a.avg_hr:
        lines.append(f"FC media: {a.avg_hr:.0f}")
    return Preview(title=f"Aggiungi un'attività: {a.exercise_type}" + (f" «{a.title}»" if a.title else ""),
                   details=lines)


@tool("write", preview=_preview_add_activity)
def add_activity(session: Session, a: ManualActivityIn, frozen: dict):
    """Adds by hand an activity done without a watch (start_time in local time, duration in seconds,
    distance in meters)."""
    run = activities.add_manual_activity(session, a)
    return WriteResult(run, {"kind": "delete_activity", "id": run["id"]})


class UpdateActivityIn(BaseModel):
    activity_id: int
    title: str | None = Field(None, max_length=200, description="Nuovo titolo ('' per toglierlo)")
    exercise_type: ExerciseType | None = None

    @model_validator(mode="after")
    def _something(self):
        if self.title is None and self.exercise_type is None:
            raise ValueError("indica title o exercise_type")
        return self


def _preview_update_activity(session: Session, a: UpdateActivityIn, emit) -> Preview:
    run = activities.run_summary(activities.get_run(session, a.activity_id))
    lines = [_activity_line(run)]
    if a.exercise_type:
        lines.append(f"Tipo: {run['exercise_type']} → {a.exercise_type}")
    if a.title is not None:
        lines.append(f"Titolo: {run['title'] or '—'} → {a.title or '—'}")
    return Preview(title=f"Modifica l'attività {a.activity_id}", details=lines)


@tool("write", preview=_preview_update_activity)
def update_activity(session: Session, a: UpdateActivityIn, frozen: dict):
    """Changes the title or type of an activity (e.g. a walk recorded as a run)."""
    run = activities.get_run(session, a.activity_id)
    undo = {"kind": "update_activity", "id": run.id, "title": run.title or "", "exercise_type": run.exercise_type}
    return WriteResult(activities.update_activity(session, a.activity_id, a.title, a.exercise_type), undo)


class ActivityIdIn(BaseModel):
    activity_id: int


def _preview_delete_activity(session: Session, a: ActivityIdIn, emit) -> Preview:
    run = activities.run_summary(activities.get_run(session, a.activity_id))
    return Preview(title=f"Elimina l'attività {a.activity_id}",
                   details=[_activity_line(run), "Verranno eliminati anche FC, GPS e best effort"])


@tool("write", preview=_preview_delete_activity)
def delete_activity(session: Session, a: ActivityIdIn, frozen: dict):
    """Deletes an activity with its data (HR, GPS, best efforts)."""
    snap = activities.activity_snapshot(session, a.activity_id)
    return WriteResult(activities.delete_activity(session, a.activity_id),
                       {"kind": "restore_activity", "snapshot": snap})


# ---------- sleep ----------

def _preview_add_sleep(session: Session, a: health.ManualSleepIn, emit) -> Preview:
    bed = (to_utc_naive(a.end) - to_utc_naive(a.start)).total_seconds() / 60
    lines = [f"Dalle {_dt(a.start)} alle {_dt(a.end)}", f"A letto {bed // 60:.0f} h {bed % 60:02.0f}"]
    if a.awake_min:
        lines.append(f"Svegli {a.awake_min:.0f} min, dormito {(bed - a.awake_min) / 60:.1f} h")
    return Preview(title="Aggiungi un pisolino a mano" if a.is_nap else "Aggiungi un sonno a mano", details=lines)


@tool("write", preview=_preview_add_sleep)
def add_sleep(session: Session, a: health.ManualSleepIn, frozen: dict):
    """Adds by hand a sleep the watch did not record (start and end in local time, awake_min =
    minutes awake in bed). No stages. is_nap omitted = decided from the times."""
    s = health.add_manual_sleep(session, a)
    return WriteResult(s, {"kind": "delete_sleep", "id": s["id"]})


class SleepIdIn(BaseModel):
    sleep_id: int


def _preview_delete_sleep(session: Session, a: SleepIdIn, emit) -> Preview:
    s = health.sleep_detail(session, a.sleep_id)
    if s["source"] != "manual":
        raise ToolError("Si possono eliminare solo i sonni inseriti a mano")
    return Preview(title=f"Elimina il sonno inserito a mano del {s['night']}",
                   details=[f"{s['local_start'][11:16]} → {s['local_end'][11:16]}, dormito {(s['duration_min'] or 0) / 60:.1f} h"])


@tool("write", preview=_preview_delete_sleep)
def delete_sleep(session: Session, a: SleepIdIn, frozen: dict):
    """Deletes a manually entered sleep (source 'manual'); the watch ones cannot be deleted."""
    snap = session.get(SleepSession, a.sleep_id)
    snap = snap.model_dump(mode="json") if snap else None
    return WriteResult(health.delete_manual_sleep(session, a.sleep_id), {"kind": "restore_sleep", "snapshot": snap})


def _undo_add_sleep(session, u):
    if session.get(SleepSession, u["id"]):
        health.delete_manual_sleep(session, u["id"])
    return {"deleted": u["id"]}


# ---------- undo ----------

def _undo_delete_meal(session, u):
    if session.get(Meal, u["id"]):
        meals.delete_meal(session, u["id"])
    return {"deleted": u["id"]}


UNDO = {
    "delete_meal": _undo_delete_meal,
    "delete_meals": lambda s, u: [_undo_delete_meal(s, {"id": i}) for i in u["ids"]],
    "many": lambda s, u: [undo(s, step) for step in reversed(u["steps"])],   # in reverse order
    "restore_meal": lambda s, u: meals.restore_meal(s, u["snapshot"]),
    "delete_catalog": lambda s, u: meals.delete_catalog_item(s, u["id"]),
    "restore_catalog": lambda s, u: meals.restore_catalog_item(s, u["snapshot"]),
    "delete_activity": lambda s, u: activities.delete_activity(s, u["id"]),
    "restore_activity": lambda s, u: activities.restore_activity(s, u["snapshot"]),
    "update_activity": lambda s, u: activities.update_activity(s, u["id"], u["title"], u["exercise_type"]),
    "delete_sleep": _undo_add_sleep,
    "restore_sleep": lambda s, u: health.restore_manual_sleep(s, u["snapshot"]),
}


def undo(session: Session, spec: dict):
    return UNDO[spec["kind"]](session, spec)
