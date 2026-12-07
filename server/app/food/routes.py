import json
import queue
import threading
import time
from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from .. import food
from ..db import get_session
from ..deps import require_dashboard
from . import saved, service
from .service import CatalogIn, MealIn, MealItemIn

router = APIRouter()

MAX_AUDIO_BYTES = 15 * 1024 * 1024
MAX_IMAGE_BYTES = 15 * 1024 * 1024


def require_food():
    if not food.enabled():
        if not food.db_ready():
            raise HTTPException(503, "DB alimenti non ancora disponibile: si scarica al primo avvio (FOOD_DB_URL nel file .env)")
        from .model import problem
        raise HTTPException(503, f"Analisi pasti non configurata: {problem()}")


# ---------- AI analysis ----------

class AnalyzeIn(BaseModel):
    query: str
    # true = the text can contain several meals: the result is {"meals": [{meal_type, eaten_at, text, foods}]}
    split: bool = False


def _check_query(q: str):
    if not q or len(q.strip()) < 3:
        raise HTTPException(400, "Testo troppo corto")


@router.post("/api/food/analyze", dependencies=[Depends(require_dashboard), Depends(require_food)])
def analyze(payload: AnalyzeIn):
    """NDJSON stream: one {"type":"step"} line for each engine step, then "result" or "error"."""
    _check_query(payload.query)
    from .llm import analyze_meal

    events: queue.Queue = queue.Queue()
    t0 = time.monotonic()

    def emit(icon: str, text: str, level: str = "info"):
        food.log(f"[food] {icon} {text}")
        events.put({"type": "step", "icon": icon, "text": text, "level": level,
                    "t": round(time.monotonic() - t0, 2)})

    def worker():
        try:
            if payload.split:
                from .day import plan_meals
                meals = plan_meals(payload.query.strip(), emit)
                events.put({"type": "result", "meals": meals, "t": round(time.monotonic() - t0, 2)})
            else:
                foods = analyze_meal(payload.query.strip(), emit)
                events.put({"type": "result", "foods": foods, "t": round(time.monotonic() - t0, 2)})
        except Exception as e:
            food.log(f"[food] ❌ {e}")
            events.put({"type": "error", "detail": str(e), "t": round(time.monotonic() - t0, 2)})
        finally:
            events.put(None)                    # the stream always closes, even if something goes wrong above

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        while (ev := events.get()) is not None:
            yield json.dumps(ev, ensure_ascii=False) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- background analysis (Meals page): survives reload and tab switch ----------

class AnalysisIn(BaseModel):
    query: str = Field(max_length=4000)


class DraftIn(BaseModel):
    draft: dict


@router.post("/api/food/analyses", dependencies=[Depends(require_dashboard), Depends(require_food)])
def start_analysis(payload: AnalysisIn, session: Session = Depends(get_session)):
    _check_query(payload.query)
    from . import jobs
    return jobs.start(session, payload.query)


@router.get("/api/food/analyses/current", dependencies=[Depends(require_dashboard)])
def current_analysis(session: Session = Depends(get_session)):
    from . import jobs
    return {"analysis": jobs.current(session)}


@router.get("/api/food/analyses/{analysis_id}", dependencies=[Depends(require_dashboard)])
def get_analysis(analysis_id: int, after: int = Query(0, ge=0), session: Session = Depends(get_session)):
    from . import jobs
    return jobs.get(session, analysis_id, after)


@router.put("/api/food/analyses/{analysis_id}/draft", dependencies=[Depends(require_dashboard)])
def save_analysis_draft(analysis_id: int, payload: DraftIn, session: Session = Depends(get_session)):
    from . import jobs
    return jobs.save_draft(session, analysis_id, payload.draft)


@router.post("/api/food/analyses/{analysis_id}/close", dependencies=[Depends(require_dashboard)])
def close_analysis(analysis_id: int, session: Session = Depends(get_session)):
    from . import jobs
    return jobs.close(session, analysis_id)


@router.post("/api/food/transcribe", dependencies=[Depends(require_dashboard), Depends(require_food)])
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
    from .model import transcription_problem
    if (p := transcription_problem()) is not None:
        raise HTTPException(503, p.capitalize())
    try:
        return {"text": transcribe(data, mime)}
    except Exception as e:
        raise HTTPException(502, f"Trascrizione non riuscita: {e}")


@router.post("/api/food/photo", dependencies=[Depends(require_dashboard), Depends(require_food)])
def describe_photo(file: UploadFile, note: str = Form("", max_length=4000)):
    """Meal photo -> text description (Gemini, or Claude if it is the meals model), to check and then analyze like a typed meal."""
    data = file.file.read(MAX_IMAGE_BYTES + 1)
    if not data:
        raise HTTPException(400, "Foto vuota")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Foto troppo grande (max 15 MB)")
    mime = (file.content_type or "image/jpeg").split(";")[0]
    if not mime.startswith("image/"):
        raise HTTPException(415, "Il file non è un'immagine")
    from .model import ModelUnavailable, describe_photo as describe, photo_problem
    if (p := photo_problem()) is not None:
        raise HTTPException(503, p.capitalize())
    try:
        return {"text": describe(data, mime, note)}
    except ModelUnavailable as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        raise HTTPException(502, f"Analisi della foto non riuscita: {e}")


@router.post("/api/log_meal", dependencies=[Depends(require_food)])
def log_meal_compat(payload: AnalyzeIn):
    """Compatibility with the old food_tracker test Android app: same response, nothing saved."""
    _check_query(payload.query)
    from .llm import analyze_meal
    try:
        foods = analyze_meal(payload.query.strip(), lambda icon, text, level="info": food.log(f"[food] {icon} {text}"))
    except Exception as e:
        raise HTTPException(502, str(e))
    keys = ("name", "brand", "amount_g", "base_calories_100g", "base_protein_100g", "base_carbs_100g",
            "base_fat_100g", "final_calories", "final_protein", "final_carbs", "final_fat")
    return {"foods": [{"db_id": f.get("ref_id"), **{k: f.get(k) for k in keys}} for f in foods]}


# ---------- saved meals ----------

@router.post("/api/meals", dependencies=[Depends(require_dashboard)])
def create_meal(payload: MealIn, session: Session = Depends(get_session)):
    """If that day already has a meal of the same type, the items are added to it."""
    return service.log_meal(session, payload)["meal"]


@router.get("/api/meals")
def list_meals(start: date | None = None, end: date | None = None,
               limit: int = Query(300, le=5000), session: Session = Depends(get_session)):
    return {"meals": service.list_meals(session, start, end, limit)}


@router.get("/api/meals/daily")
def meals_daily(days: int = Query(30, ge=1, le=366), session: Session = Depends(get_session)):
    return {"days": service.meals_daily(session, days)}


@router.get("/api/meals/{meal_id}")
def get_meal(meal_id: int, session: Session = Depends(get_session)):
    return service.get_meal(session, meal_id)


class MealPatch(BaseModel):
    eaten_at: datetime | None = None
    meal_type: str | None = None


@router.patch("/api/meals/{meal_id}", dependencies=[Depends(require_dashboard)])
def update_meal(meal_id: int, payload: MealPatch, session: Session = Depends(get_session)):
    return service.update_meal(session, meal_id, payload.eaten_at, payload.meal_type)


@router.delete("/api/meals/{meal_id}", dependencies=[Depends(require_dashboard)])
def delete_meal(meal_id: int, session: Session = Depends(get_session)):
    return service.delete_meal(session, meal_id)


class ItemsIn(BaseModel):
    items: list[MealItemIn] = Field(min_length=1, max_length=50)


@router.post("/api/meals/{meal_id}/items", dependencies=[Depends(require_dashboard)])
def add_meal_items(meal_id: int, payload: ItemsIn, session: Session = Depends(get_session)):
    return service.add_meal_items(session, meal_id, payload.items)


class ItemPatch(service.Per100):
    amount_g: float | None = Field(None, ge=0, le=10000)
    amount: float | None = Field(None, ge=0, le=100000)
    unit: str | None = None
    name: str | None = Field(None, max_length=200)


@router.patch("/api/meal-items/{item_id}", dependencies=[Depends(require_dashboard)])
def update_meal_item(item_id: int, payload: ItemPatch, session: Session = Depends(get_session)):
    per100 = service.Per100.model_validate(payload.model_dump(include=set(service.Per100.model_fields))).values()
    return service.update_meal_item(session, item_id, payload.amount_g, payload.amount, payload.unit, per100,
                                    name=payload.name)


class MoveIn(BaseModel):
    meal_id: int


@router.post("/api/meal-items/{item_id}/move", dependencies=[Depends(require_dashboard)])
def move_meal_item(item_id: int, payload: MoveIn, session: Session = Depends(get_session)):
    return service.move_meal_item(session, item_id, payload.meal_id)


@router.delete("/api/meal-items/{item_id}", dependencies=[Depends(require_dashboard)])
def delete_meal_item(item_id: int, session: Session = Depends(get_session)):
    return service.delete_meal_item(session, item_id)


# ---------- personal catalog ----------

@router.get("/api/food/catalog")
def list_catalog(session: Session = Depends(get_session)):
    from . import saved
    return {"items": service.list_catalog(session), "taken_today": sorted(saved.taken_today(session))}


@router.post("/api/food/catalog", dependencies=[Depends(require_dashboard)])
def add_catalog(payload: CatalogIn, session: Session = Depends(get_session)):
    return service.add_catalog_item(session, payload)


@router.patch("/api/food/catalog/{item_id}", dependencies=[Depends(require_dashboard)])
def update_catalog(item_id: int, payload: dict, session: Session = Depends(get_session)):
    return service.update_catalog_item(session, item_id, payload)


@router.delete("/api/food/catalog/{item_id}", dependencies=[Depends(require_dashboard)])
def delete_catalog(item_id: int, session: Session = Depends(get_session)):
    return service.delete_catalog_item(session, item_id)


@router.post("/api/food/catalog/{item_id}/apply", dependencies=[Depends(require_dashboard)])
def apply_catalog(item_id: int, payload: saved.ApplyIn, session: Session = Depends(get_session)):
    out = saved.apply_catalog(session, item_id, payload)
    return {"meal": out["meal"], "created": out["created"]}


@router.get("/api/food/search", dependencies=[Depends(require_dashboard)])
def search_food(q: str = Query(min_length=2, max_length=100), session: Session = Depends(get_session)):
    """Search for the saved meals form: first the personal catalog, then the food DB (if available)."""
    from .catalog import search_catalog
    rows, errors = search_catalog(session, q), []
    if food.enabled():
        from .search import search_foods
        found, errors = search_foods(q, top_k=8)
        rows += found
    return {"results": rows, "errors": [str(e) for e in errors]}


# ---------- food groups ----------

@router.get("/api/food/groups")
def food_groups_status(session: Session = Depends(get_session)):
    from sqlalchemy import func
    from sqlmodel import select

    from ..models import MealItem
    from . import groups
    missing = session.exec(select(func.count()).select_from(MealItem).where(MealItem.food_group == "")).one()
    return {"groups": groups.GROUPS, "missing": missing, "status": groups.status}


@router.post("/api/food/groups/backfill", dependencies=[Depends(require_dashboard), Depends(require_food)])
def food_groups_backfill():
    from . import groups
    return {"started": groups.start_backfill(), "status": groups.status}


# ---------- My meals ----------

@router.get("/api/food/saved")
def list_saved(session: Session = Depends(get_session)):
    return {"meals": saved.list_saved(session)}


@router.post("/api/food/saved", dependencies=[Depends(require_dashboard)])
def create_saved(payload: saved.SavedMealIn, session: Session = Depends(get_session)):
    return saved.create_saved(session, payload)


@router.get("/api/food/saved/{saved_id}")
def get_saved(saved_id: int, session: Session = Depends(get_session)):
    return saved.get_saved(session, saved_id)


@router.patch("/api/food/saved/{saved_id}", dependencies=[Depends(require_dashboard)])
def update_saved(saved_id: int, payload: dict, session: Session = Depends(get_session)):
    return saved.update_saved(session, saved_id, payload)


@router.delete("/api/food/saved/{saved_id}", dependencies=[Depends(require_dashboard)])
def delete_saved(saved_id: int, session: Session = Depends(get_session)):
    return saved.delete_saved(session, saved_id)


@router.post("/api/food/saved/{saved_id}/apply", dependencies=[Depends(require_dashboard)])
def apply_saved(saved_id: int, payload: saved.ApplyIn, session: Session = Depends(get_session)):
    out = saved.apply_saved(session, saved_id, payload)
    return {"meal": out["meal"], "created": out["created"]}


class SaveAsIn(BaseModel):
    name: str | None = Field(None, max_length=120)
    meal_type: str | None = None


@router.post("/api/meals/{meal_id}/save-as", dependencies=[Depends(require_dashboard)])
def save_meal_as(meal_id: int, payload: SaveAsIn, session: Session = Depends(get_session)):
    return saved.from_meal(session, meal_id, payload.name, payload.meal_type)


@router.post("/api/meals/items/{item_id}/log", dependencies=[Depends(require_dashboard)])
def log_meal_item(item_id: int, payload: saved.ApplyIn, session: Session = Depends(get_session)):
    """Logs a history item again (same amount, or `amount` in its unit)."""
    out = saved.log_item(session, item_id, payload)
    return {"meal": out["meal"], "created": out["created"]}


class ToCatalogIn(BaseModel):
    name: str | None = Field(None, max_length=200)


@router.post("/api/meals/items/{item_id}/to-catalog", dependencies=[Depends(require_dashboard)])
def meal_item_to_catalog(item_id: int, payload: ToCatalogIn, session: Session = Depends(get_session)):
    return saved.item_to_catalog(session, item_id, payload.name)


# ---------- analysis ----------

@router.get("/api/food/stats/trends")
def stats_trends(period: str = Query("week", pattern="^(week|month)$"), n: int = Query(12, ge=2, le=36),
                 session: Session = Depends(get_session)):
    from . import stats
    return stats.trends(session, period, n)


@router.get("/api/food/stats/summary")
def stats_summary(period: str = Query("week", pattern="^(week|month)$"), session: Session = Depends(get_session)):
    from . import stats
    return stats.summary(session, period)


@router.get("/api/food/stats/top")
def stats_top(days: int = Query(90, ge=7, le=730), by: str = Query("food", pattern="^(food|meal)$"),
              limit: int = Query(15, ge=1, le=50), session: Session = Depends(get_session)):
    from . import stats
    return stats.top(session, days, by, limit)


@router.get("/api/food/stats/supplements")
def stats_supplements(days: int = Query(56, ge=7, le=365), session: Session = Depends(get_session)):
    from . import stats
    return stats.supplements(session, days)


@router.get("/api/food/score")
def nutrition_score(weeks: int = Query(12, ge=1, le=52), session: Session = Depends(get_session)):
    from . import score
    return score.weekly(session, weeks)
