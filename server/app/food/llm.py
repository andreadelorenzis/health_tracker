"""Meal parsing with the meals model (food/model.py): tool calls on search_food_db, then a JSON log.

`analyze_meal` receives a callback `emit(icon, text, level)` called at every step of the engine:
the dashboard streams it, and every step is also printed in the container logs.
"""
import json
import time
from typing import Callable

from pydantic import BaseModel, Field
from sqlmodel import Session

from ..agent.types import Msg, ToolSpec
from ..db import get_engine
from . import model
from .catalog import search_catalog
from .lookup import remember
from .search import search_foods
from .groups import DESCRIPTION as FOOD_GROUP_DESCRIPTION
from .groups import normalize as normalize_group
from .service import normalize_unit
from .model import ModelUnavailable, unavailable  # noqa: F401  (raised to the callers)

Emit = Callable[..., None]
# model calls of one analysis: the searches (usually all in the first one) and the final answer
MAX_STEPS = 5


class FoodLog(BaseModel):
    ref_id: str = Field(description="The exact 'id' of the chosen search result (barcode, FDC id or 'catalog:<n>').")
    source: str = Field(description="The 'source' of the chosen result: 'catalog' or 'db'.")
    kind: str = Field(description="'supplement' for supplements (creatine, vitamins, capsules...), otherwise 'food'.")
    name: str = Field(description="The exact name from the search result.")
    brand: str = Field(description="The exact brand from the search result (empty string if none).")
    amount: float = Field(description="The quantity in `unit` (e.g. 6 for '6g', 1 for '1 banana', 30 for '2 cucchiai' -> 30 g, "
                                      "2 for '2 capsule').")
    unit: str = Field(description="Foods: only 'g', 'ml' or 'pz' ('pz' = pieces counted by the user, e.g. '1 banana'). "
                                  "Supplements: the unit as stated by the user (g, mg, capsule, UI, ...).")
    amount_g: float = Field(description="Weight in grams used for the nutrition math.")
    estimated_amount: bool = Field(description="True if amount_g was estimated from a count, size or household measure "
                                               "(e.g. '1 banana', '2 cucchiai').")
    food_group: str = Field(description=FOOD_GROUP_DESCRIPTION)
    base_calories_100g: float
    base_protein_100g: float
    base_carbs_100g: float
    base_fat_100g: float
    base_fiber_100g: float
    final_calories: float
    final_protein: float
    final_carbs: float
    final_fat: float
    final_fiber: float


class MealLog(BaseModel):
    foods: list[FoodLog]


SYSTEM_INSTRUCTION = (
    "You are a strict data-extraction engine that parses meal descriptions (often in Italian) into nutritional logs.\n\n"
    "RULES:\n"
    "1. For each distinct food or supplement mentioned, extract a clean search keyword (strip numbers, weights, and sizes) and call `search_food_db` EXACTLY ONCE.\n"
    "   - Example: '200g bonduelle cereali' -> search 'bonduelle cereali'\n"
    "   - Example: '1 medium banana' -> search 'banana'\n"
    "   - Example: '6g di creatina' -> search 'creatina'\n"
    "2. UNITS (foods): `unit` is only 'g', 'ml' or 'pz'. NEVER query the database to find unit weights or conversions.\n"
    "   - Grams or ml stated by the user: keep them (e.g. '200g pasta' -> amount 200, unit 'g', amount_g 200).\n"
    "   - Whole items counted by the user (e.g. '1 banana', '2 mele', '1 uovo', '3 fette biscottate'): amount = the count, "
    "unit = 'pz', amount_g = realistic estimated weight of all the pieces (e.g. 1 medium banana = 118, 1 large egg = 50), "
    "estimated_amount = true.\n"
    "   - Household measures or vague portions (e.g. '2 cucchiai di burro di arachidi', '1 tazza di latte', 'una fetta di pane', "
    "'un piatto di pasta'): convert to estimated grams: amount = amount_g = the estimate (e.g. 2 cucchiai of peanut butter = 30), "
    "unit = 'g' ('ml' for drinks), estimated_amount = true. Do NOT use 'cucchiaio', 'tazza', 'fetta' or similar as unit.\n"
    "   - If the chosen result has a `default_unit` other than 'g' and the user gives no unit, use that unit.\n"
    "3. MATCH SELECTION: Select the best matching candidate from the tool's response. Results with source 'catalog' come from the "
    "user's personal catalog: prefer them whenever they match. The first tool response for any item is final. "
    "Do NOT re-query or search alternative spellings.\n"
    "4. IDS: You MUST populate `ref_id` and `source` with the exact `id` and `source` of the chosen result.\n"
    "5. SUPPLEMENTS: set `kind` to 'supplement' for supplements (and for catalog results whose kind is 'supplement'). "
    "Keep `amount` and `unit` as stated by the user (e.g. 6 g, 400 mg, 2 capsule, 1000 UI). If the user gives no dose and the "
    "catalog result has a `default_amount`, use `default_amount` and `default_unit`. For `amount_g`: mg -> divide by 1000; "
    "capsules or other units -> use the result's `notes` (e.g. '1 capsula ≈ 1 g'), otherwise 0.\n"
    "6. MATH: Calculate `final_x = (base_x_100g * amount_g) / 100` for calories, protein, carbs, fat and fiber. "
    "Missing base values count as 0."
)


SEARCH_TOOL = ToolSpec(
    name="search_food_db",
    description="Search the user's personal catalog and the food database for nutritional values (per 100g) of a "
                "specific food, brand or supplement.",
    parameters={"type": "object", "required": ["food_name"], "properties": {"food_name": {
        "type": "string",
        "description": "The clean name and/or brand of the item (e.g., 'banana', 'bonduelle cereali', 'creatina'). "
                       "DO NOT include quantities, units, weight queries, or serving sizes in this parameter."}}})

FINALIZE = ("Stop searching. Using ONLY the database items already retrieved in this conversation, "
            "output the final MealLog JSON now.")
SEARCH_FIRST = ("Do not answer in words and do not ask questions. Call search_food_db for every food in the text now; "
                "for unclear words, use the most likely reading.")


def analyze_meal(text: str, emit: Emit) -> list[dict]:
    """Returns the list of FoodLog (dicts). Raises RuntimeError if the model does not finish,
    ModelUnavailable if the model cannot serve the request."""
    try:
        return _analyze_meal(text, emit)
    except Exception as e:
        u = unavailable(e)
        if u is None:
            raise
        raise u from e


def _analyze_meal(text: str, emit: Emit) -> list[dict]:
    seen: dict[str, dict] = {}        # id -> row returned to the model in this request
    cache: dict[str, list] = {}       # normalized query -> results

    def search_food_db(food_name: str) -> list[dict]:
        key = food_name.strip().casefold()
        # the model sometimes repeats the search with a result's exact name: answer without the DB
        reuse = cache.get(key) or [r for r in seen.values()
                                   if key in (r["name"].casefold(), f"{r.get('brand') or ''} {r['name']}".strip().casefold())]
        if reuse:
            emit("♻️", f"«{food_name}» già cercato: riuso i risultati")
            return reuse
        emit("🔎", f"Cerco «{food_name}»")
        try:
            with Session(get_engine()) as s:
                catalog = search_catalog(s, food_name)
            if catalog:
                emit("📒", f"Catalogo personale: {', '.join(c['name'] for c in catalog)}")
            t0 = time.monotonic()
            rows, errors = search_foods(food_name, top_k=3)
            for err in errors:
                emit("❌", f"Shard {err}", "error")
            results = catalog + rows
            top = results[0] if results else None
            top_label = f"{top['name']}{' · ' + top['brand'] if top.get('brand') else ''}" if top else "nessuno"
            emit("📊", f"{len(rows)} risultati dal DB in {time.monotonic() - t0:.1f}s · migliore: {top_label}")
            cache[key] = results
            remember(rows)
            seen.update({r["id"]: r for r in results})
            return results
        except Exception as e:
            emit("❌", f"Errore DB: {e}", "error")
            return [{"error": str(e)}]

    emit("🧠", f"Analizzo «{text}» con {model.label()}")
    messages = [Msg(role="user", text=text)]
    log = None
    nudged = False
    for step in range(MAX_STEPS):
        tools = [SEARCH_TOOL] if step < MAX_STEPS - 1 else []
        if not tools:
            emit("⚠️", "Il modello non ha concluso: forzo la risposta con i risultati già trovati", "warn")
            messages.append(Msg(role="user", text=FINALIZE))
        turn = model.complete(SYSTEM_INSTRUCTION, messages, tools, MealLog)
        messages.append(Msg(role="assistant", text=turn.text, tool_calls=turn.tool_calls, meta=turn.meta))
        if turn.tool_calls and tools:
            for c in turn.tool_calls:
                if c.name != SEARCH_TOOL.name or c.meta.get("args_error") or not str(c.args.get("food_name") or "").strip():
                    result = {"error": c.meta.get("args_error") or "Usa search_food_db con food_name"}
                else:
                    result = {"results": search_food_db(str(c.args["food_name"]))}
                messages.append(Msg(role="tool", tool_call_id=c.id, name=c.name, result=result, meta=c.meta))
            continue
        log = model.parse_json(turn.text)
        if log is not None and isinstance(log.get("foods"), list):
            break
        if not tools:
            break
        if not seen and not nudged:
            # answered in words before any search (e.g. a question about an unclear word): one reminder to search,
            # otherwise the forced answer below has nothing to use and comes back empty
            print(f"[food] il modello ha risposto senza cercare: {turn.text[:300]!r}", flush=True)
            emit("↩️", "Il modello ha risposto senza cercare: gli chiedo di cercare gli alimenti", "warn")
            nudged = True
            messages.append(Msg(role="user", text=SEARCH_FIRST))
            continue
        # text without JSON: one last call that must give the JSON, without tools
        emit("⚠️", "Il modello non ha concluso: forzo la risposta con i risultati già trovati", "warn")
        messages.append(Msg(role="user", text=FINALIZE))
        turn = model.complete(SYSTEM_INSTRUCTION, messages, [], MealLog)
        log = model.parse_json(turn.text)
        break

    if log is None or not isinstance(log.get("foods"), list):
        reason = turn.meta.get("finish_reason") if turn else None
        raise RuntimeError(f"Il modello non è riuscito a concludere (finish_reason={reason}). "
                           "Prova a riformulare o semplificare la frase.")

    foods = [f for f in log["foods"] if isinstance(f, dict)]
    if not foods:                         # an empty list is a failure, not a meal: say what the model wrote
        said = next((m.text.strip() for m in reversed(messages) if m.role == "assistant" and m.text.strip()
                     and model.parse_json(m.text) is None), "")
        raise RuntimeError("Il modello non ha restituito nessun alimento" + (f": «{said[:300]}»" if said else "")
                           + ". Prova a riformulare la frase.")
    fixed = sum(_ground(f, seen) for f in foods)
    if fixed:
        emit("🔗", f"Corretti id o valori di {fixed} voci con i dati originali del DB", "warn")
    guessed = [f["name"] for f in foods if f.get("source") == "ai"]
    if guessed:
        emit("✳️", f"Non trovati nel DB, valori stimati dal modello: {', '.join(guessed)}", "warn")
    _fill_fiber(foods)
    for f in foods:
        normalize_unit(f)
        f["food_group"] = normalize_group(f.get("food_group"), f.get("kind") or "food")
    emit("🧮", f"Calcolati i valori di {len(foods)} voci")
    return foods


# ---------- missing fiber ----------
# In the DB fiber is often missing (in the EU it is optional on labels) and the data load stored it as 0:
# «unknown» and «zero» cannot be told apart. For DB items with 0 fiber the model estimates a typical value,
# without searching. Fiber only: the other DB values are reliable and are not touched. Silent for the user,
# only in the container logs.

class _Fiber(BaseModel):
    i: int
    fiber_100g: float = Field(description="Typical dietary fiber in g per 100 g; 0 if the food has none")


class _FiberList(BaseModel):
    items: list[_Fiber]


_FIBER_PROMPT = """For each food, give its typical dietary fiber content in grams per 100 g, as eaten, from standard
food composition tables. Use the name, brand and the macros per 100 g to understand exactly what the food is.
Foods without fiber (meat, fish, eggs, milk, yogurt, cheese, oils, butter, sugar, plain drinks) get 0.
If you are unsure what the food is, answer 0.

Foods (JSON):
{foods}"""


def _estimate_fiber(items: list[dict]) -> dict[int, float]:
    """{index: fiber per 100 g} estimated by the model, without tools."""
    out = model.ask_json(_FIBER_PROMPT.format(foods=json.dumps(items, ensure_ascii=False)), _FiberList)
    return {x["i"]: x["fiber_100g"] for x in out.get("items", []) if isinstance(x, dict) and "i" in x}


def _fill_fiber(foods: list[dict]) -> int:
    """Estimates the fiber of DB items that have it at 0. Returns how many items it corrected."""
    todo = [(n, f) for n, f in enumerate(foods)
            if f.get("source") == "db" and f.get("kind") != "supplement"
            and not f.get("base_fiber_100g") and (f.get("amount_g") or 0) > 0]
    if not todo:
        return 0
    items = [{"i": n, "name": f.get("name"), "brand": f.get("brand") or "",
              **{f"{m}_100g": f.get(f"base_{m}_100g") or 0 for m in ("calories", "protein", "carbs", "fat")}}
             for n, f in todo]
    try:
        est = _estimate_fiber(items)
    except Exception as e:
        print(f"[food] stima fibre non riuscita: {e}", flush=True)
        return 0
    fixed = 0
    for n, f in todo:
        v = est.get(n)
        if not isinstance(v, (int, float)) or v <= 0:
            continue
        # physical cap: protein + carbs + fat + fiber do not exceed 100 g, and never above 50 g
        room = 100 - sum(f.get(f"base_{m}_100g") or 0 for m in ("protein", "carbs", "fat"))
        v = round(min(float(v), 50.0, max(room, 0.0)), 1)
        if v <= 0:
            continue
        f["base_fiber_100g"] = v
        f["final_fiber"] = round(v * f["amount_g"] / 100, 2)
        fixed += 1
        print(f"[food] fibre stimate per «{f.get('name')}»: {v} g/100 g", flush=True)
    return fixed


MACROS = ("calories", "protein", "carbs", "fat", "fiber")


def _ground(food: dict, seen: dict[str, dict]) -> bool:
    """Realigns id, source and values per 100 g to the row actually returned by the search.

    The model sometimes miscopies barcodes or numbers: we trust only amount and choice.
    An item that matches no result becomes an AI estimate (`source: "ai"`), flagged in the pages.
    Returns True if it had to correct something.
    """
    row = seen.get(food.get("ref_id"))
    if row is None:
        name, brand = (food.get("name") or "").casefold(), (food.get("brand") or "").casefold()
        candidates = [r for r in seen.values() if r["name"].casefold() == name]
        row = next((r for r in candidates if (r.get("brand") or "").casefold() == brand), None) or \
            (candidates[0] if candidates else None)
    if row is None:                       # not from the search: values written by the model, i.e. an estimate
        food.update(source="ai", ref_id=None)
        return False
    changed = food.get("ref_id") != row["id"]
    food.update(ref_id=row["id"], source=row["source"], name=row["name"], brand=row.get("brand") or "")
    if row.get("kind") == "supplement":
        food["kind"] = "supplement"
        if row["source"] == "catalog":
            food["unit"] = catalog_unit(food.get("unit"), row.get("default_unit"))
    elif row.get("food_group"):
        food["food_group"] = row["food_group"]          # catalog food: the group chosen by the user
    for m in MACROS:
        true = row.get(f"{m}_100g") or 0.0
        if abs((food.get(f"base_{m}_100g") or 0) - true) > 0.05:
            changed = True
        food[f"base_{m}_100g"] = true
        food[f"final_{m}"] = round(true * (food.get("amount_g") or 0) / 100, 2)
    return changed


# synonyms of «one piece» for supplements: «2 pillole» of a capsule supplement are 2 capsules
COUNT_UNITS = {"capsula", "capsule", "cps", "pillola", "pillole", "pastiglia", "pastiglie", "compressa", "compresse",
               "softgel", "perla", "perle", "pz", "pezzo", "pezzi", "tavoletta", "tavolette"}


def catalog_unit(unit: str | None, default_unit: str | None) -> str:
    """Unit of a catalog supplement: the catalog's one if it is the same (case and spaces aside)
    or a counting synonym, otherwise the one the user said (e.g. mg instead of g)."""
    u, d = (unit or "").strip(), (default_unit or "").strip()
    if not d:
        return u or "g"
    if not u or u.casefold() == d.casefold() or (u.casefold() in COUNT_UNITS and d.casefold() in COUNT_UNITS):
        return d
    return u


def transcribe(audio: bytes, mime_type: str) -> str:
    return model.transcribe(audio, mime_type)
