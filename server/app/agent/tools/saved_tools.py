"""Tools for saved meals («I miei pasti») and for logging saved meals and catalog items without AI."""
from datetime import date

from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session

from ...food import saved
from ...food import service as meals
from ...food.service import MealItemIn
from .registry import Preview, ToolError, WriteResult, tool
from .write import ITEMS_DESC, UNDO, Items, MealType, _item_line, _items


def _saved_lines(items) -> list[str]:
    return [_item_line(i) for i in items]


# ---------- read ----------

class NoArgs(BaseModel):
    pass


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def list_saved_meals(session: Session, a: NoArgs):
    """Lists the user's saved meals («I miei pasti»): id, name, suggested type, items and totals, how many times
    they were used. To log them use log_saved_meal; for supplements and catalog foods
    (list_catalog) use log_catalog_item."""
    return {"saved_meals": [{k: m[k] for k in ("id", "name", "meal_type", "use_count", "totals")} |
                            {"items": [f"{i['name']} {i['amount']:g} {i['unit']}" for i in m["items"]]}
                            for m in saved.list_saved(session)]}


# ---------- write ----------

class SaveMealTemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="Nome del pasto salvato, es. 'Colazione solita'")
    meal_id: int | None = Field(None, description="Copia le voci di questo pasto dello storico (da list_meals)")
    items: Items | None = Field(None, min_length=1, max_length=30, description="In alternativa a meal_id. " + ITEMS_DESC)
    meal_type: MealType | None = Field(None, description="Tipo proposto quando lo si registra")

    @model_validator(mode="after")
    def _source(self):
        if (self.meal_id is None) == (self.items is None):
            raise ValueError("indica meal_id oppure items (uno solo)")
        return self


def _preview_save_template(session: Session, a: SaveMealTemplateIn, emit) -> Preview:
    if a.meal_id is not None:
        m = meals.get_meal(session, a.meal_id)
        items = [MealItemIn.model_validate(i).model_dump() for i in m["items"]]
    else:
        items = _items(session, a.items)
    return Preview(title=f"Salva «{a.name}» tra i miei pasti", details=_saved_lines(items), args={"items": items})


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_save_template)
def save_meal_template(session: Session, a: SaveMealTemplateIn, frozen: dict):
    """Saves a meal in «I miei pasti», to log it again later without analysis: from a meal in the
    history (meal_id) or from the given items (items: from analyze_meal_text or chosen with search_food)."""
    sm = saved.create_saved(session, saved.SavedMealIn(name=a.name, meal_type=a.meal_type,
                                                       items=[MealItemIn(**i) for i in frozen["items"]]))
    return WriteResult(sm, {"kind": "delete_saved", "id": sm["id"]})


class UpdateSavedIn(BaseModel):
    saved_meal_id: int
    name: str | None = Field(None, min_length=1, max_length=120)
    meal_type: MealType | None = None
    items: Items | None = Field(None, min_length=1, max_length=30,
                                description="Se indicato, sostituisce TUTTE le voci con queste. " + ITEMS_DESC)

    @model_validator(mode="after")
    def _something(self):
        if self.name is None and self.meal_type is None and self.items is None:
            raise ValueError("indica almeno name, meal_type o items")
        return self


def _preview_update_saved(session: Session, a: UpdateSavedIn, emit) -> Preview:
    cur = saved.get_saved(session, a.saved_meal_id)
    lines, frozen = [], {}
    if a.name:
        lines.append(f"Nome: {cur['name']} → {a.name}")
    if a.meal_type:
        lines.append(f"Tipo: {cur['meal_type'] or '—'} → {a.meal_type}")
    if a.items:
        items = _items(session, a.items)
        frozen["items"] = items
        lines.append({"label": "Voci prima", "items": _saved_lines(cur["items"])})
        lines.append({"label": "Voci dopo", "items": _saved_lines(items)})
    return Preview(title=f"Modifica il pasto salvato «{cur['name']}»", details=lines, args=frozen or None)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_update_saved)
def update_saved_meal(session: Session, a: UpdateSavedIn, frozen: dict):
    """Edits a saved meal: name, suggested type and/or all the items (from analyze_meal_text or chosen with search_food)."""
    snap = saved.snapshot_saved(session, a.saved_meal_id)
    changes = {k: v for k, v in {"name": a.name, "meal_type": a.meal_type}.items() if v is not None}
    if frozen.get("items"):
        changes["items"] = frozen["items"]
    return WriteResult(saved.update_saved(session, a.saved_meal_id, changes), {"kind": "restore_saved", "snapshot": snap})


class SavedIdIn(BaseModel):
    saved_meal_id: int


def _preview_delete_saved(session: Session, a: SavedIdIn, emit) -> Preview:
    cur = saved.get_saved(session, a.saved_meal_id)
    return Preview(title=f"Elimina il pasto salvato «{cur['name']}»", details=_saved_lines(cur["items"]))


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_delete_saved)
def delete_saved_meal(session: Session, a: SavedIdIn, frozen: dict):
    """Deletes a saved meal (meals already logged do not change)."""
    snap = saved.snapshot_saved(session, a.saved_meal_id)
    return WriteResult(saved.delete_saved(session, a.saved_meal_id), {"kind": "restore_saved", "snapshot": snap})


class WhereIn(BaseModel):
    day: date | None = Field(None, description="Giorno locale YYYY-MM-DD. Default oggi")
    meal_type: MealType
    time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
                             description="Ora locale HH:MM, solo se l'utente la dice")


class LogSavedIn(WhereIn):
    saved_meal_id: int
    factor: float = Field(1.0, gt=0, le=10, description="Moltiplicatore delle quantità, es. 0.5 per mezza porzione")


def _where_line(session: Session, a: WhereIn) -> str:
    day_ = a.day or saved.meal_day.now_local().date()
    existing = saved.service.target_meal(session, day_, a.meal_type)
    when = f"{a.meal_type} del {day_:%d/%m/%Y}"
    return f"Aggiunto alla {when} già registrata" if existing else f"Nuovo pasto: {when}" + (f" alle {a.time}" if a.time else "")


def _preview_log_saved(session: Session, a: LogSavedIn, emit) -> Preview:
    cur = saved.get_saved(session, a.saved_meal_id)
    items = saved.saved_items(session, a.saved_meal_id, a.factor)
    if not items:
        raise ToolError("Il pasto salvato non ha voci")
    kcal = sum((i["base_calories_100g"] or 0) * i["amount_g"] / 100 for i in items)
    return Preview(title=f"Registra «{cur['name']}»{f' ×{a.factor:g}' if a.factor != 1 else ''} · {kcal:.0f} kcal",
                   details=[_where_line(session, a), *_saved_lines(items)])


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_log_saved)
def log_saved_meal(session: Session, a: LogSavedIn, frozen: dict):
    """Logs a saved meal (list_saved_meals) on a day and meal type, without analysis. If that day
    already has a meal of the same type the items are added to it."""
    out = saved.apply_saved(session, a.saved_meal_id, saved.ApplyIn(**a.model_dump(include={"day", "meal_type", "time", "factor"})))
    return WriteResult(out["meal"], out["undo"])


class LogCatalogIn(WhereIn):
    item_id: int = Field(description="Id della voce del catalogo (list_catalog)")
    amount: float | None = Field(None, gt=0, le=100000,
                                 description="Quantità nell'unità del catalogo; default la dose fissa dell'integratore")


def _preview_log_catalog(session: Session, a: LogCatalogIn, emit) -> Preview:
    c = meals.get_catalog_item(session, a.item_id)
    try:
        entry = saved.catalog_item_entry(c, a.amount)
    except Exception as e:
        raise ToolError(str(e)) from e
    return Preview(title=f"Registra {c.name} {entry['amount']:g} {entry['unit']}",
                   details=[_where_line(session, a), _item_line(entry)])


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_log_catalog)
def log_catalog_item(session: Session, a: LogCatalogIn, frozen: dict):
    """Logs a supplement or a food from the personal catalog (list_catalog) with its fixed dose, or the
    given amount, without analysis. If that day already has a meal of the same type it is added to it."""
    out = saved.apply_catalog(session, a.item_id, saved.ApplyIn(**a.model_dump(include={"day", "meal_type", "time", "amount"})))
    return WriteResult(out["meal"], out["undo"])


UNDO.update({
    "delete_saved": lambda s, u: saved.delete_saved(s, u["id"]),
    "restore_saved": lambda s, u: saved.restore_saved(s, u["snapshot"]),
})
