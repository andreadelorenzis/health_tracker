"""Voci di un pasto scelte dall'assistente tra i risultati di `search_food`, senza passare da Gemini.

L'assistente indica solo la scelta (id del risultato) e le quantità; nome, marca e valori per 100 g vengono sempre
dalla riga originale: dal catalogo personale per gli id «catalog:<n>», altrimenti dai risultati delle ricerche
recenti (tenuti in memoria) o, se il server nel frattempo è ripartito, da una nuova ricerca per nome.
"""
import json
import threading
from collections import OrderedDict

from pydantic import BaseModel, Field
from sqlmodel import Session

from ..models import CatalogItem
from .catalog import catalog_row
from .groups import DESCRIPTION as FOOD_GROUP_DESCRIPTION

_MAX = 3000
_rows: "OrderedDict[str, dict]" = OrderedDict()
_lock = threading.Lock()
MACROS = ("calories", "protein", "carbs", "fat", "fiber")


class ItemRef(BaseModel):
    ref_id: str = Field(min_length=1, max_length=80,
                        description="L'id esatto di un risultato di search_food (barcode, id FDC o 'catalog:<n>')")
    name: str = Field(min_length=1, max_length=200, description="Il nome di quel risultato, come restituito")
    amount: float = Field(gt=0, le=100000, description="Quantità nell'unità `unit` (es. 1 per '1 banana', 150 per '150 g')")
    unit: str = Field("g", min_length=1, max_length=20,
                      description="Alimenti: 'g', 'ml' o 'pz' (pezzi contati). Integratori: l'unità detta (g, mg, capsule...)")
    amount_g: float = Field(ge=0, le=10000, description="Peso in grammi per i calcoli (stimato se l'unità non è g/ml)")
    estimated_amount: bool = Field(False, description="True se amount_g è stimato da pezzi o misure casalinghe")
    food_group: str = Field("", description="Solo per i risultati del database (non del catalogo). " + FOOD_GROUP_DESCRIPTION)


def parse_json_list(v):
    """Alcuni client MCP (con uno schema vecchio in cache) mandano la lista come stringa JSON."""
    if isinstance(v, str) and v.lstrip().startswith("["):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def remember(rows: list[dict]) -> None:
    """Annota le righe restituite da una ricerca, per riconoscerle quando l'assistente le sceglie."""
    with _lock:
        for r in rows:
            if r.get("id") and r.get("source") == "db":
                _rows[str(r["id"])] = r
                _rows.move_to_end(str(r["id"]))
        while len(_rows) > _MAX:
            _rows.popitem(last=False)


def _find(session: Session, ref: ItemRef) -> dict | None:
    if ref.ref_id.startswith("catalog:"):
        try:
            item = session.get(CatalogItem, int(ref.ref_id.split(":", 1)[1]))
        except ValueError:
            return None
        return catalog_row(item) if item else None
    with _lock:
        row = _rows.get(ref.ref_id)
    if row is None:                                   # server ripartito dopo la ricerca: la ripetiamo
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
            raise ValueError(f"«{ref.name}» (id {ref.ref_id}) non è tra i risultati di search_food: cercalo di nuovo e usa l'id restituito")
        kind = row.get("kind") or "food"
        unit = ref.unit.strip()
        if kind == "supplement" and row["source"] == "catalog":
            unit = catalog_unit(unit, row.get("default_unit"))
        item = {
            "kind": kind, "source": row["source"], "ref_id": str(row["id"]),
            "name": row["name"], "brand": row.get("brand") or "",
            "amount": ref.amount, "unit": unit, "amount_g": ref.amount_g, "estimated_amount": ref.estimated_amount,
            "food_group": row.get("food_group") or ref.food_group,
            **{f"base_{m}_100g": row.get(f"{m}_100g") or 0.0 for m in MACROS},
        }
        normalize_unit(item)
        out.append(MealItemIn.model_validate(item).model_dump())
    return out


def describe(items: list[dict]) -> str:
    """Testo del pasto (raw_text) ricostruito dalle voci."""
    return ", ".join(f"{i['name']} {i['amount']:g} {i['unit']}" for i in items)
