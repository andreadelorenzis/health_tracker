"""Più pasti in un solo testo: «a colazione yogurt, a pranzo pasta, ieri sera pizza».

1. `split_meals`: una chiamata a Gemini divide il testo in pasti, ciascuno con tipo, giorno ed eventuale ora
   (le parole relative come «ieri» le risolve il modello, che riceve data e ora correnti).
2. `analyze_parts`: il motore dei pasti (`llm.analyze_meal`) analizza ogni pasto, in parallelo.
3. `meal_datetime`: senza ora, l'orario tipico del tipo di pasto.

Lo usano la pagina Pasti (`POST /api/food/analyze` con `split: true`) e il tool `log_day_meals` dell'assistente.
"""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from typing import Callable

from pydantic import BaseModel, Field

from .. import config

MEAL_TYPES = ("colazione", "spuntino mattina", "pranzo", "spuntino pomeriggio", "cena", "spuntino sera")
# orario usato quando l'utente non lo dice
MEAL_TIMES = {"colazione": time(8, 0), "spuntino mattina": time(10, 30), "pranzo": time(13, 0),
              "spuntino pomeriggio": time(16, 30), "cena": time(21, 0), "spuntino sera": time(22, 30)}
MAX_MEALS = 8

Emit = Callable[..., None]


def now_local() -> datetime:
    return datetime.now(config.LOCAL_TZ).replace(tzinfo=None, second=0, microsecond=0)


def guess_meal_type(t: datetime) -> str:
    h = t.hour + t.minute / 60
    if h < 5:
        return "spuntino sera"
    return ("colazione" if h < 10 else "spuntino mattina" if h < 12 else "pranzo" if h < 15
            else "spuntino pomeriggio" if h < 19 else "cena" if h < 22 else "spuntino sera")


def normalize_meal_type(meal_type: str | None, at: datetime | None = None) -> str | None:
    """Il vecchio «spuntino» generico diventa lo spuntino della fascia oraria del pasto (pomeriggio se non si sa)."""
    if meal_type != "spuntino":
        return meal_type
    guess = guess_meal_type(at) if at else ""
    return guess if guess.startswith("spuntino") else "spuntino pomeriggio"


def meal_datetime(meal_type: str, day: date | None = None, at: str | None = None,
                  now: datetime | None = None) -> datetime:
    """Ora locale (naive) del pasto: l'ora detta dall'utente, altrimenti l'orario tipico del pasto."""
    now = now or now_local()
    day = day or now.date()
    if at:
        return datetime.combine(day, time.fromisoformat(at))
    return datetime.combine(day, MEAL_TIMES.get(meal_type, now.time()))

# ---------- 1. divisione del testo in pasti ----------

class _Part(BaseModel):
    meal_type: str = Field(description="colazione | spuntino mattina | pranzo | spuntino pomeriggio | cena | spuntino sera, "
                                       "oppure stringa vuota se il testo non lo dice")
    day: str = Field(description="Giorno del pasto, YYYY-MM-DD")
    time: str = Field(description="Ora HH:MM solo se il testo la dice, altrimenti stringa vuota")
    text: str = Field(description="Gli alimenti di questo pasto con le quantità, copiati dal testo")


class _Split(BaseModel):
    meals: list[_Part]


_SPLIT_PROMPT = """Dividi la descrizione dei pasti dell'utente nei singoli pasti.
Adesso è {weekday} {now:%Y-%m-%d}, ore {now:%H:%M}.

Regole:
- Un elemento per ogni pasto nominato (colazione, spuntini, pranzo, merenda, cena, dopocena). Se il testo non nomina
  nessun pasto, restituisci UN solo elemento con tutto il testo e meal_type vuoto.
- meal_type: uno spuntino prende la fascia in cui cade: dopo colazione / metà mattina → spuntino mattina; dopo pranzo,
  "merenda" → spuntino pomeriggio; dopo cena, "dopocena", di notte → spuntino sera. Uno spuntino senza indizi sulla
  fascia → spuntino pomeriggio. "ieri sera" senza altro → cena.
- day: risolvi le date relative («ieri», «lunedì», «il 12») rispetto ad adesso; se non dice niente, oggi.
- time: solo se il testo indica un orario per quel pasto (es. «alle 13:30», «verso le 8»), altrimenti "".
- text: copia gli alimenti e le quantità di quel pasto così come sono scritti, senza aggiungere né togliere niente.
  Integratori e bevande vanno nel pasto in cui sono nominati.

Testo dell'utente:
{text}"""

_WEEKDAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


def _ask_split(text: str, now: datetime) -> list[dict]:
    from google.genai import types
    from .llm import get_client
    resp = get_client().models.generate_content(
        model=config.FOOD_LLM_MODEL,
        contents=_SPLIT_PROMPT.format(weekday=_WEEKDAYS[now.weekday()], now=now, text=text),
        config=types.GenerateContentConfig(temperature=0.0, response_mime_type="application/json",
                                           response_schema=_Split),
    )
    return json.loads(resp.text or "{}").get("meals") or []


def split_meals(text: str, emit: Emit, now: datetime | None = None) -> list[dict]:
    """[{meal_type, eaten_at (datetime locale naive), text}]. Se la divisione non riesce, il testo resta un pasto solo;
    se Gemini non può servire la richiesta (sovraccarico, limiti) l'analisi si ferma con ModelUnavailable."""
    from .llm import unavailable
    now = now or now_local()
    single = [{"meal_type": guess_meal_type(now), "eaten_at": now, "text": text}]
    emit("✂️", "Divido il testo nei singoli pasti")
    try:
        raw = _ask_split(text, now)
    except Exception as e:
        if (u := unavailable(e)) is not None:
            emit("⛔", str(u), "error")
            raise u from e
        emit("⚠️", f"Divisione non riuscita ({e}): lo tratto come un pasto solo", "warn")
        return single
    out = []
    for p in raw[:MAX_MEALS]:
        part_text = (p.get("text") or "").strip()
        if len(part_text) < 2:
            continue
        try:
            day = date.fromisoformat(p.get("day") or "")
        except ValueError:
            day = now.date()
        if not now.date() - timedelta(days=60) <= day <= now.date() + timedelta(days=1):
            day = now.date()                                   # data assurda: meglio oggi
        at = (p.get("time") or "").strip()
        try:
            at = time.fromisoformat(at).strftime("%H:%M") if at else None
        except ValueError:
            at = None
        meal_type = normalize_meal_type((p.get("meal_type") or "").strip().lower(),
                                        datetime.combine(day, time.fromisoformat(at)) if at else None)
        if meal_type not in MEAL_TYPES:
            meal_type = guess_meal_type(datetime.combine(day, time.fromisoformat(at))) if at else guess_meal_type(now)
        out.append({"meal_type": meal_type, "eaten_at": meal_datetime(meal_type, day, at, now), "text": part_text})
    if not out:
        return single
    if len(out) > 1:
        emit("🍽️", f"{len(out)} pasti: " + ", ".join(m["meal_type"] for m in out))
    return out


# ---------- 2. analisi degli alimenti di ogni pasto ----------

def analyze_parts(texts: list[str], emit: Emit, labels: list[str] | None = None) -> list[list[dict]]:
    """Esegue `llm.analyze_meal` su ogni testo, 2 alla volta (limite di richieste al minuto di Gemini). Gli errori vengono rilanciati."""
    from . import llm
    if len(texts) == 1:
        return [llm.analyze_meal(texts[0], emit)]
    lock = threading.Lock()

    def one(i: int):
        def tagged(icon, msg, level="info"):
            with lock:
                emit(icon, f"{labels[i] if labels else i + 1}: {msg}", level)
        return llm.analyze_meal(texts[i], tagged)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(one, range(len(texts))))


def plan_meals(text: str, emit: Emit, now: datetime | None = None) -> list[dict]:
    """Testo libero → [{meal_type, eaten_at (ISO locale), text, foods}]."""
    parts = split_meals(text, emit, now)
    foods = analyze_parts([p["text"] for p in parts], emit, [p["meal_type"] for p in parts])
    return [{**p, "eaten_at": p["eaten_at"].isoformat(timespec="minutes"), "foods": f} for p, f in zip(parts, foods)]
