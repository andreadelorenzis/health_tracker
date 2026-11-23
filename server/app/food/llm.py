"""Parsing dei pasti con Gemini (function calling su search_food_db) e trascrizione audio.

`analyze_meal` riceve una callback `emit(icon, text, level)` chiamata a ogni passo del motore:
la dashboard la mostra in streaming, e ogni passo viene anche stampato nei log del container.
"""
import json
import threading
import time
from typing import Callable

from pydantic import BaseModel, Field
from sqlmodel import Session

from .. import config
from ..db import get_engine
from .catalog import search_catalog
from .lookup import remember
from .search import search_foods
from .groups import DESCRIPTION as FOOD_GROUP_DESCRIPTION
from .groups import normalize as normalize_group
from .service import normalize_unit

Emit = Callable[..., None]

_client = None
_client_lock = threading.Lock()


def get_client():
    """Client condiviso. Il lock serve ai pasti analizzati in parallelo: due client creati insieme farebbero
    chiudere al garbage collector la connessione di quello scartato mentre è ancora in uso."""
    global _client
    with _client_lock:
        if _client is None:
            from google import genai
            from google.genai import types
            # piano gratuito: 15 richieste al minuto; con più pasti insieme si sfora, quindi si riprova con attesa
            retry = types.HttpRetryOptions(attempts=6, initial_delay=4, max_delay=30, exp_base=2,
                                           http_status_codes=[429, 500, 502, 503, 504])
            _client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(retry_options=retry))
        return _client


class ModelUnavailable(RuntimeError):
    """Gemini non può servire la richiesta (sovraccarico, limite di richieste, errore del server), già dopo i tentativi
    del client: l'analisi si ferma invece di proseguire con passi di ripiego."""


def unavailable(e: Exception) -> ModelUnavailable | None:
    """L'errore tradotto in ModelUnavailable se viene dal servizio (429 o 5xx), altrimenti None."""
    from google.genai.errors import APIError
    if isinstance(e, ModelUnavailable):
        return e
    if not isinstance(e, APIError) or not (e.code == 429 or e.code >= 500):
        return None
    if e.code == 503:
        msg = "Gemini è sovraccarico in questo momento. Riprova tra qualche minuto."
    elif e.code == 429:
        msg = "Raggiunto il limite di richieste a Gemini. Riprova tra qualche minuto."
    else:
        msg = f"Gemini non risponde (errore {e.code}). Riprova più tardi."
    return ModelUnavailable(msg)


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


def analyze_meal(text: str, emit: Emit) -> list[dict]:
    """Restituisce la lista di FoodLog (dict). Solleva RuntimeError se il modello non conclude,
    ModelUnavailable se Gemini non può servire la richiesta."""
    try:
        return _analyze_meal(text, emit)
    except Exception as e:
        u = unavailable(e)
        if u is None:
            raise
        raise u from e


def _analyze_meal(text: str, emit: Emit) -> list[dict]:
    from google.genai import types

    seen: dict[str, dict] = {}        # id -> riga restituita al modello in questa richiesta
    cache: dict[str, list] = {}       # ricerca normalizzata -> risultati

    def search_food_db(food_name: str) -> list[dict]:
        """
        Search the user's personal catalog and the food database for nutritional values (per 100g) of a specific food, brand or supplement.

        Args:
            food_name: The clean name and/or brand of the item (e.g., 'banana', 'bonduelle cereali', 'creatina').
                       DO NOT include quantities, units, weight queries, or serving sizes in this parameter.
        """
        key = food_name.strip().casefold()
        # il modello a volte ripete la ricerca col nome esatto di un risultato: rispondiamo senza DB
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

    emit("🧠", f"Analizzo «{text}» con {config.FOOD_LLM_MODEL}")
    config_ = types.GenerateContentConfig(
        tools=[search_food_db],
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=MealLog,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=4),
        system_instruction=SYSTEM_INSTRUCTION,
    )
    chat = get_client().chats.create(model=config.FOOD_LLM_MODEL, config=config_)
    response = chat.send_message(text)

    if not response.text:
        emit("⚠️", "Il modello non ha concluso: forzo la risposta con i risultati già trovati", "warn")
        finalize_config = types.GenerateContentConfig(
            temperature=0.0,
            response_mime_type="application/json",
            response_schema=MealLog,
        )
        response = chat.send_message(
            "Stop searching. Using ONLY the database items already retrieved in this conversation, "
            "output the final MealLog JSON now.",
            config=finalize_config,
        )

    if not response.text:
        finish_reason = None
        try:
            finish_reason = response.candidates[0].finish_reason
        except Exception:
            pass
        raise RuntimeError(f"Il modello non è riuscito a concludere (finish_reason={finish_reason}). "
                           "Prova a riformulare o semplificare la frase.")

    foods = json.loads(response.text).get("foods", [])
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


# ---------- fibre mancanti ----------
# Nel DB le fibre mancano spesso (in UE sono facoltative in etichetta) e il caricamento su TiDB le ha messe a 0:
# «sconosciuto» e «zero» non si distinguono. Per le voci del DB con fibre a 0 il modello stima un valore tipico,
# senza ricerca. Solo le fibre: gli altri valori del DB sono affidabili e non si toccano. Silenzioso per l'utente,
# solo nei log del container.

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
    """{indice: fibre per 100 g} stimate dal modello, senza strumenti."""
    from google.genai import types
    resp = get_client().models.generate_content(
        model=config.FOOD_LLM_MODEL,
        contents=_FIBER_PROMPT.format(foods=json.dumps(items, ensure_ascii=False)),
        config=types.GenerateContentConfig(temperature=0.0, response_mime_type="application/json",
                                           response_schema=_FiberList),
    )
    return {x["i"]: x["fiber_100g"] for x in json.loads(resp.text or "{}").get("items", [])}


def _fill_fiber(foods: list[dict]) -> int:
    """Stima le fibre delle voci del DB che le hanno a 0. Restituisce quante voci ha corretto."""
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
        # tetto fisico: proteine + carboidrati + grassi + fibre non superano 100 g, e mai oltre 50 g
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
    """Riallinea id, fonte e valori per 100 g alla riga davvero restituita dalla ricerca.

    Il modello a volte ricopia male i barcode o i numeri: ci fidiamo solo di quantità e scelta.
    Una voce che non corrisponde a nessun risultato diventa una stima dell'IA (`source: "ai"`), segnalata nelle pagine.
    Restituisce True se ha dovuto correggere qualcosa.
    """
    row = seen.get(food.get("ref_id"))
    if row is None:
        name, brand = (food.get("name") or "").casefold(), (food.get("brand") or "").casefold()
        candidates = [r for r in seen.values() if r["name"].casefold() == name]
        row = next((r for r in candidates if (r.get("brand") or "").casefold() == brand), None) or \
            (candidates[0] if candidates else None)
    if row is None:                       # non viene dalla ricerca: valori scritti dal modello, cioè una stima
        food.update(source="ai", ref_id=None)
        return False
    changed = food.get("ref_id") != row["id"]
    food.update(ref_id=row["id"], source=row["source"], name=row["name"], brand=row.get("brand") or "")
    if row.get("kind") == "supplement":
        food["kind"] = "supplement"
        if row["source"] == "catalog":
            food["unit"] = catalog_unit(food.get("unit"), row.get("default_unit"))
    elif row.get("food_group"):
        food["food_group"] = row["food_group"]          # alimento del catalogo: il gruppo scelto dall'utente
    for m in MACROS:
        true = row.get(f"{m}_100g") or 0.0
        if abs((food.get(f"base_{m}_100g") or 0) - true) > 0.05:
            changed = True
        food[f"base_{m}_100g"] = true
        food[f"final_{m}"] = round(true * (food.get("amount_g") or 0) / 100, 2)
    return changed


# sinonimi di «un pezzo» per gli integratori: «2 pillole» di un integratore in capsule sono 2 capsule
COUNT_UNITS = {"capsula", "capsule", "cps", "pillola", "pillole", "pastiglia", "pastiglie", "compressa", "compresse",
               "softgel", "perla", "perle", "pz", "pezzo", "pezzi", "tavoletta", "tavolette"}


def catalog_unit(unit: str | None, default_unit: str | None) -> str:
    """Unità di un integratore del catalogo: quella del catalogo se è la stessa (a meno di maiuscole e spazi)
    o un sinonimo di conteggio, altrimenti quella detta dall'utente (es. mg invece di g)."""
    u, d = (unit or "").strip(), (default_unit or "").strip()
    if not d:
        return u or "g"
    if not u or u.casefold() == d.casefold() or (u.casefold() in COUNT_UNITS and d.casefold() in COUNT_UNITS):
        return d
    return u


def transcribe(audio: bytes, mime_type: str) -> str:
    from google.genai import types
    response = get_client().models.generate_content(
        model=config.FOOD_LLM_MODEL,
        contents=[
            types.Part.from_bytes(data=audio, mime_type=mime_type),
            "Trascrivi fedelmente questo audio in italiano. È la descrizione di un pasto: "
            "rispondi solo con il testo trascritto, senza commenti.",
        ],
        config=types.GenerateContentConfig(temperature=0.0),
    )
    return (response.text or "").strip()
