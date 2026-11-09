import json
import queue
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import config, food
from ..db import get_session
from ..deps import require_token
from ..models import CatalogItem, Meal, MealItem
from ..timeutil import iso, local, to_utc_naive

router = APIRouter()

MACROS = ("calories", "protein", "carbs", "fat", "fiber")
MAX_AUDIO_BYTES = 15 * 1024 * 1024


def require_food():
    if not food.enabled():
        raise HTTPException(503, "Tracking pasti non configurato: imposta GEMINI_API_KEY e TIDB_* nel file .env")


# ---------- analisi con l'AI ----------

class AnalyzeIn(BaseModel):
    query: str


def _check_query(q: str):
    if not q or len(q.strip()) < 3:
        raise HTTPException(400, "Testo troppo corto")


@router.post("/api/food/analyze", dependencies=[Depends(require_token), Depends(require_food)])
def analyze(payload: AnalyzeIn):
    """Stream NDJSON: una riga {"type":"step"} per ogni passo del motore, poi "result" o "error"."""
    _check_query(payload.query)
    from .llm import analyze_meal

    events: queue.Queue = queue.Queue()
    t0 = time.monotonic()

    def emit(icon: str, text: str, level: str = "info"):
        print(f"[food] {icon} {text}", flush=True)
        events.put({"type": "step", "icon": icon, "text": text, "level": level,
                    "t": round(time.monotonic() - t0, 2)})

    def worker():
        try:
            foods = analyze_meal(payload.query.strip(), emit)
            events.put({"type": "result", "foods": foods, "t": round(time.monotonic() - t0, 2)})
        except Exception as e:
            print(f"[food] ❌ {e}", flush=True)
            events.put({"type": "error", "detail": str(e), "t": round(time.monotonic() - t0, 2)})
        events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        while (ev := events.get()) is not None:
            yield json.dumps(ev, ensure_ascii=False) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/food/transcribe", dependencies=[Depends(require_token), Depends(require_food)])
def transcribe_audio(file: UploadFile):
    data = file.file.read(MAX_AUDIO_BYTES + 1)
    if not data:
        raise HTTPException(400, "File audio vuoto")
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Audio troppo lungo (max 15 MB)")
    mime = (file.content_type or "audio/mp4").split(";")[0]
    if mime in ("audio/x-m4a", "audio/m4a"):
        mime = "audio/mp4"
    from .llm import transcribe
    try:
        return {"text": transcribe(data, mime)}
    except Exception as e:
        raise HTTPException(502, f"Trascrizione non riuscita: {e}")


@router.post("/api/log_meal", dependencies=[Depends(require_food)])
def log_meal_compat(payload: AnalyzeIn):
    """Compatibilità con l'app Android di test del vecchio food_tracker: stessa risposta, nessun salvataggio."""
    _check_query(payload.query)
    from .llm import analyze_meal
    try:
        foods = analyze_meal(payload.query.strip(), lambda icon, text, level="info": print(f"[food] {icon} {text}"))
    except Exception as e:
        raise HTTPException(502, str(e))
    keys = ("name", "brand", "amount_g", "base_calories_100g", "base_protein_100g", "base_carbs_100g",
            "base_fat_100g", "final_calories", "final_protein", "final_carbs", "final_fat")
    return {"foods": [{"db_id": f.get("ref_id"), **{k: f.get(k) for k in keys}} for f in foods]}


# ---------- pasti salvati ----------

class MealItemIn(BaseModel):
    kind: str = "food"
    source: str = "db"
    ref_id: str | None = None
    name: str = Field(min_length=1)
    brand: str | None = None
    amount: float = Field(ge=0)
    unit: str = "g"
    amount_g: float = Field(ge=0)
    estimated_amount: bool = False
    base_calories_100g: float | None = 0
    base_protein_100g: float | None = 0
    base_carbs_100g: float | None = 0
    base_fat_100g: float | None = 0
    base_fiber_100g: float | None = 0


class MealIn(BaseModel):
    eaten_at: datetime | None = None         # senza fuso = ora locale
    meal_type: str | None = None
    raw_text: str = ""
    source: str = "dashboard"
    items: list[MealItemIn] = Field(min_length=1)


def _totals(items) -> dict:
    return {m: round(sum(getattr(i, m) or 0 for i in items), 1) for m in MACROS}


def meal_dict(meal: Meal, items: list[MealItem]) -> dict:
    return {
        "id": meal.id, "eaten_at": iso(meal.eaten_at), "local_time": local(meal.eaten_at).isoformat(),
        "meal_type": meal.meal_type, "raw_text": meal.raw_text, "source": meal.source,
        "items": [i.model_dump(exclude={"meal_id"}) for i in items],
        "totals": _totals(items),
    }


@router.post("/api/meals", dependencies=[Depends(require_token)])
def create_meal(payload: MealIn, session: Session = Depends(get_session)):
    eaten = to_utc_naive(payload.eaten_at) if payload.eaten_at else to_utc_naive(datetime.now(config.LOCAL_TZ))
    meal = Meal(eaten_at=eaten, meal_type=payload.meal_type, raw_text=payload.raw_text.strip(),
                source=payload.source)
    session.add(meal)
    session.flush()
    items = []
    for it in payload.items:
        data = it.model_dump()
        for m in MACROS:
            data[f"base_{m}_100g"] = data[f"base_{m}_100g"] or 0
        # i valori finali li ricalcola il server, non ci fidiamo dei conti del modello
        finals = {m: round(data[f"base_{m}_100g"] * it.amount_g / 100, 2) for m in MACROS}
        item = MealItem(meal_id=meal.id, **data, **finals)
        session.add(item)
        items.append(item)
    session.commit()
    session.refresh(meal)
    for i in items:
        session.refresh(i)
    return meal_dict(meal, items)


def _day_bounds(start: date | None, end: date | None):
    """Giorni locali -> limiti UTC naive."""
    lo = to_utc_naive(datetime.combine(start, datetime.min.time())) if start else None
    hi = to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time())) if end else None
    return lo, hi


def _load_meals(session: Session, start: date | None, end: date | None, limit: int | None = None):
    lo, hi = _day_bounds(start, end)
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


@router.get("/api/meals")
def list_meals(start: date | None = None, end: date | None = None,
               limit: int = Query(300, le=5000), session: Session = Depends(get_session)):
    meals, by_meal = _load_meals(session, start, end, limit)
    return {"meals": [meal_dict(m, by_meal[m.id]) for m in meals]}


@router.get("/api/meals/daily")
def meals_daily(days: int = Query(30, ge=1, le=366), session: Session = Depends(get_session)):
    """Totali per giorno (locale), inclusi i giorni vuoti, più gli integratori presi."""
    today = datetime.now(config.LOCAL_TZ).date()
    first = today - timedelta(days=days - 1)
    meals, by_meal = _load_meals(session, first, today)
    agg = {first + timedelta(days=n): {"meals": 0, **{m: 0.0 for m in MACROS}, "supp": defaultdict(float)}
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
                d["supp"][(i.name, i.unit)] += i.amount
    out = []
    for day, d in agg.items():
        supp = d.pop("supp")
        out.append({"date": day.isoformat(), **{k: (round(v, 1) if k in MACROS else v) for k, v in d.items()},
                    "supplements": [{"name": n, "unit": u, "amount": round(a, 2)} for (n, u), a in supp.items()]})
    return {"days": out}


@router.delete("/api/meals/{meal_id}", dependencies=[Depends(require_token)])
def delete_meal(meal_id: int, session: Session = Depends(get_session)):
    meal = session.get(Meal, meal_id)
    if not meal:
        raise HTTPException(404, "Pasto non trovato")
    session.delete(meal)
    session.commit()
    return {"deleted": meal_id}


# ---------- catalogo personale ----------

class CatalogIn(BaseModel):
    name: str = Field(min_length=1)
    aliases: str = ""
    kind: str = "supplement"
    default_unit: str = "g"
    calories_100g: float = 0
    protein_100g: float = 0
    carbs_100g: float = 0
    fat_100g: float = 0
    fiber_100g: float = 0
    notes: str = ""


@router.get("/api/food/catalog")
def list_catalog(session: Session = Depends(get_session)):
    items = session.exec(select(CatalogItem).order_by(CatalogItem.kind.desc(), CatalogItem.name)).all()
    return {"items": [{**i.model_dump()} for i in items]}


@router.post("/api/food/catalog", dependencies=[Depends(require_token)])
def add_catalog(payload: CatalogIn, session: Session = Depends(get_session)):
    item = CatalogItem(**payload.model_dump())
    session.add(item)
    session.commit()
    session.refresh(item)
    return item.model_dump()


@router.delete("/api/food/catalog/{item_id}", dependencies=[Depends(require_token)])
def delete_catalog(item_id: int, session: Session = Depends(get_session)):
    item = session.get(CatalogItem, item_id)
    if not item:
        raise HTTPException(404, "Voce non trovata")
    session.delete(item)
    session.commit()
    return {"deleted": item_id}
