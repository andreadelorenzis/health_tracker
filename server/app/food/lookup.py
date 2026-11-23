"""Voci strutturate dei pasti scritti dall'assistente: unico modo per i tool di scrittura di ricevere alimenti.

L'assistente indica solo la scelta (`ref_id`) e le quantità; nome, marca e valori per 100 g vengono sempre dalla riga
originale:
- «catalog:<n>»: il catalogo personale, letto dal DB;
- id del DB alimenti: le righe restituite da `search_food` o dall'analisi (tenute in memoria) o, se il server nel
  frattempo è ripartito, una nuova ricerca per nome;
- «ai:<...>»: una voce che l'analisi di Gemini non ha trovato nel DB e ha stimato (tenuta in memoria).
Senza `ref_id`, l'assistente può dichiarare una stima propria passando i valori per 100 g: la voce viene salvata come
stima dell'IA (`source: "ai"`) e l'interfaccia la segnala.
"""
import json
import threading
import uuid
from collections import OrderedDict

from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session

from ..models import CatalogItem
from .catalog import catalog_row
from .groups import DESCRIPTION as FOOD_GROUP_DESCRIPTION

_MAX = 3000
_rows: "OrderedDict[str, dict]" = OrderedDict()
_lock = threading.Lock()
MACROS = ("calories", "protein", "carbs", "fat", "fiber")


class ItemRef(BaseModel):
    ref_id: str | None = Field(None, min_length=1, max_length=80,
                               description="L'id esatto di un risultato di search_food o di una voce di analyze_meal_text "
                                           "(barcode, id FDC, 'catalog:<n>' o 'ai:<...>'). Ometterlo solo per una stima "
                                           "propria quando il DB non ha l'alimento: allora servono i valori *_100g")
    name: str = Field(min_length=1, max_length=200, description="Il nome del risultato, come restituito")
    amount: float = Field(gt=0, le=100000, description="Quantità nell'unità `unit` (es. 1 per '1 banana', 150 per '150 g')")
    unit: str = Field("g", min_length=1, max_length=20,
                      description="Alimenti: 'g', 'ml' o 'pz' (pezzi contati). Integratori: l'unità detta (g, mg, capsule...)")
    amount_g: float = Field(ge=0, le=10000, description="Peso in grammi per i calcoli (stimato se l'unità non è g/ml)")
    estimated_amount: bool = Field(False, description="True se amount_g è stimato da pezzi o misure casalinghe")
    food_group: str = Field("", description="Per i risultati del DB e le stime (non per il catalogo). " + FOOD_GROUP_DESCRIPTION)
    kind: str = Field("food", description="Solo per le stime senza ref_id: 'food' o 'supplement'")
    calories_100g: float | None = Field(None, ge=0, le=1000, description="Solo per le stime senza ref_id")
    protein_100g: float | None = Field(None, ge=0, le=100, description="Solo per le stime senza ref_id")
    carbs_100g: float | None = Field(None, ge=0, le=100, description="Solo per le stime senza ref_id")
    fat_100g: float | None = Field(None, ge=0, le=100, description="Solo per le stime senza ref_id")
    fiber_100g: float | None = Field(None, ge=0, le=100, description="Solo per le stime senza ref_id")

    @model_validator(mode="after")
    def _estimate_needs_values(self):
        if self.ref_id is None and self.calories_100g is None:
            raise ValueError(f"«{self.name}»: senza ref_id servono almeno calories_100g e gli altri valori per 100 g")
        return self


Items = list[ItemRef]


def parse_json_list(v):
    """Alcuni client MCP (con uno schema vecchio in cache) mandano la lista come stringa JSON."""
    if isinstance(v, str) and v.lstrip().startswith("["):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _store(row: dict) -> None:
    _rows[str(row["id"])] = row
    _rows.move_to_end(str(row["id"]))
    while len(_rows) > _MAX:
        _rows.popitem(last=False)


def remember(rows: list[dict]) -> None:
    """Annota le righe restituite da una ricerca, per riconoscerle quando l'assistente le sceglie."""
    with _lock:
        for r in rows:
            if r.get("id") and r.get("source") == "db":
                _store(r)


def remember_foods(foods: list[dict]) -> None:
    """Annota le voci di un'analisi (già riallineate al DB). Le stime dell'IA ricevono un id «ai:...»."""
    with _lock:
        for f in foods:
            if f.get("source") == "catalog":
                continue                                          # rilette dal catalogo
            if f.get("source") != "db" or not f.get("ref_id"):
                f["source"], f["ref_id"] = "ai", f"ai:{uuid.uuid4().hex[:10]}"
            _store({"id": f["ref_id"], "source": f["source"], "kind": f.get("kind") or "food",
                    "name": f["name"], "brand": f.get("brand") or "", "food_group": f.get("food_group") or None,
                    **{f"{m}_100g": f.get(f"base_{m}_100g") or 0.0 for m in MACROS}})


def _find(session: Session, ref: ItemRef) -> dict | None:
    if ref.ref_id is None:                                         # stima dichiarata dall'assistente
        return {"id": None, "source": "ai", "kind": ref.kind if ref.kind in ("food", "supplement") else "food",
                "name": ref.name, "brand": "", **{f"{m}_100g": getattr(ref, f"{m}_100g") or 0.0 for m in MACROS}}
    if ref.ref_id.startswith("catalog:"):
        try:
            item = session.get(CatalogItem, int(ref.ref_id.split(":", 1)[1]))
        except ValueError:
            return None
        return catalog_row(item) if item else None
    with _lock:
        row = _rows.get(ref.ref_id)
    if row is None and not ref.ref_id.startswith("ai:"):          # server ripartito dopo la ricerca: la ripetiamo
        from . import enabled
        if not enabled():
            return None
        from .search import search_foods
        rows, _ = search_foods(ref.name, top_k=10)
        remember(rows)
        row = next((r for r in rows if str(r["id"]) == ref.ref_id), None)
    return row


def resolve(session: Session, refs: list[ItemRef]) -> list[dict]:
    """Voci pronte per MealItemIn. ValueError se un id non corrisponde a nessun risultato."""
    from .llm import catalog_unit
    from .service import MealItemIn, normalize_unit
    out = []
    for ref in refs:
        row = _find(session, ref)
        if row is None:
            hint = ("rifai analyze_meal_text" if (ref.ref_id or "").startswith("ai:")
                    else "cercalo di nuovo con search_food e usa l'id restituito")
            raise ValueError(f"«{ref.name}» (id {ref.ref_id}) non è tra i risultati recenti: {hint}")
        kind = row.get("kind") or "food"
        unit = ref.unit.strip()
        if kind == "supplement" and row["source"] == "catalog":
            unit = catalog_unit(unit, row.get("default_unit"))
        item = {
            "kind": kind, "source": row["source"], "ref_id": None if row["source"] == "ai" else str(row["id"]),
            "name": row["name"], "brand": row.get("brand") or "",
            "amount": ref.amount, "unit": unit, "amount_g": ref.amount_g, "estimated_amount": ref.estimated_amount,
            "food_group": row.get("food_group") or ref.food_group,
            **{f"base_{m}_100g": row.get(f"{m}_100g") or 0.0 for m in MACROS},
        }
        normalize_unit(item)
        out.append(MealItemIn.model_validate(item).model_dump())
    return out


def as_refs(foods: list[dict]) -> list[dict]:
    """Le voci di un'analisi nel formato di `items` dei tool di scrittura, con i valori per informazione."""
    out = []
    for f in foods:
        kcal = (f.get("base_calories_100g") or 0) * (f.get("amount_g") or 0) / 100
        out.append({"ref_id": f.get("ref_id"), "name": f["name"], "brand": f.get("brand") or "",
                    "amount": f["amount"], "unit": f["unit"], "amount_g": f["amount_g"],
                    "estimated_amount": bool(f.get("estimated_amount")), "food_group": f.get("food_group") or "",
                    "source": f.get("source"), "kcal": round(kcal), "ai_estimate": f.get("source") == "ai"})
    return out


def describe(items: list[dict]) -> str:
    """Testo del pasto (raw_text) ricostruito dalle voci."""
    return ", ".join(f"{i['name']} {i['amount']:g} {i['unit']}" for i in items)
