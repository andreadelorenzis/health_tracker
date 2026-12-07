import tempfile
import threading
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import Session, select

from . import activities, ai_models, assets, backup, coach, config, dashboard, food, insights, mcp_server, modules, nutrition_report, personality
from .agent.routes import router as agent_router
from .db import get_engine, get_session
from .deps import require_dashboard, require_token, token_required
from .errors import ServiceError
from .food.routes import router as food_router
from .gym.routes import router as gym_router
from .healthdata.routes import router as health_router
from .ingest import IngestIn, ingest
from .models import Run, RunSource
from .timeutil import iso


def _warmup_food():
    try:
        from .food.search import warmup
        warmup()
    except Exception as e:
        print(f"[food] modello di embedding non caricato: {e}")


@asynccontextmanager
async def lifespan(_app):
    get_engine()
    from .food import jobs
    with Session(get_engine()) as s:
        jobs.recover(s)
    if food.enabled():
        threading.Thread(target=_warmup_food, daemon=True).start()
        if config.FOOD_GROUPS_AUTO:
            from .food.groups import start_backfill
            start_backfill()
    from .healthdata import resting
    resting.start_backfill()                     # daily resting heart rate of the days still without it
    assets.start()                               # food DB and exercise images, if missing in data/
    coach.start_scheduler()
    backup.start_scheduler()
    async with mcp_server.endpoint.lifespan():
        yield


app = FastAPI(title="Health Tracker", lifespan=lifespan)
app.include_router(food_router)
app.include_router(agent_router)
app.include_router(coach.router)
app.include_router(personality.router)
app.include_router(ai_models.router)
app.include_router(nutrition_report.router)
app.include_router(health_router)
app.include_router(dashboard.router)
app.include_router(gym_router)
app.include_router(insights.router)
app.include_router(backup.router)


@app.exception_handler(ServiceError)
async def service_error(_request: Request, exc: ServiceError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.detail})


# ---------- ingest (Android app) ----------

@app.post("/api/ingest/runs", dependencies=[Depends(require_token)])
def ingest_runs(payload: IngestIn, session: Session = Depends(get_session)):
    return ingest(session, payload)


@app.get("/api/ingest/last-sync", dependencies=[Depends(require_token)])
def last_sync(source: str = "health_connect", session: Session = Depends(get_session)):
    """End of the last run received from that source: the app reads from here onwards."""
    last = session.exec(
        select(func.max(Run.end_time)).join(RunSource, RunSource.run_id == Run.id)
        .where(RunSource.source == source)
    ).first()
    return {"source": source, "last_end_time": iso(last)}


# ---------- history import ----------

@app.post("/api/import/samsung-export", dependencies=[Depends(require_token)])
def import_samsung(file: UploadFile, session: Session = Depends(get_session)):
    from .importers.samsung_export import import_export
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "export.zip"
        with path.open("wb") as f:
            while chunk := file.file.read(1 << 20):
                f.write(chunk)
        out = import_export(session, path)
    from .healthdata import resting
    resting.backfill(session)
    return out


# ---------- dashboard ----------

@app.get("/api/config")
def get_config(request: Request, session: Session = Depends(get_session)):
    from .healthdata.resting import typical
    return {"hr_max": config.HR_MAX, "hr_rest": typical(session), "timezone": str(config.LOCAL_TZ),
            "food_enabled": food.enabled(),
            "downloads": assets.status(),
            "token_required": token_required(request), "min_activity_s": config.MIN_ACTIVITY_S,
            "modules": modules.enabled(session)}


@app.get("/api/modules")
def get_modules(session: Session = Depends(get_session)):
    return modules.state(session)


@app.put("/api/modules", dependencies=[Depends(require_dashboard)])
def put_modules(payload: modules.ModulesIn, session: Session = Depends(get_session)):
    modules.save(session, payload.enabled)
    return modules.state(session)


@app.get("/api/runs")
def list_runs(
    start: date | None = None, end: date | None = None,
    limit: int = Query(100, le=2000), offset: int = 0, include_short: bool = False,
    session: Session = Depends(get_session),
):
    return activities.list_runs(session, start, end, limit, offset, include_short)


@app.get("/api/runs/{run_id}")
def get_run(run_id: int, session: Session = Depends(get_session)):
    from .gym.service import session_for_run
    return {**activities.run_detail(session, run_id), "gym_session": session_for_run(session, run_id)}


@app.get("/api/stats/summary")
def stats_summary(period: Literal["week", "month", "year"] = "week",
                  count: int = Query(12, ge=1, le=520),
                  session: Session = Depends(get_session)):
    return activities.stats_summary(session, period, count)


@app.get("/api/stats/records")
def stats_records(session: Session = Depends(get_session)):
    return activities.stats_records(session)


@app.get("/api/stats/trend")
def stats_trend(session: Session = Depends(get_session)):
    """One row per run (chronological order) for the trend charts."""
    return activities.stats_trend(session)


# ---------- activities (all types) ----------

@app.get("/api/activities")
def list_activities(
    start: date | None = None, end: date | None = None, type: str | None = None,
    include_short: bool = False, session: Session = Depends(get_session),
):
    """All the activities in the local date range [start, end], most recent first.

    Aggregations per day/week/month are done by the dashboard: there is little data.
    """
    return {"activities": activities.list_activities(session, start, end, type, include_short=include_short)}


@app.get("/api/activities/types")
def activity_types(include_short: bool = False, session: Session = Depends(get_session)):
    """Activity types present in the data, for the dashboard filter."""
    return activities.activity_types(session, include_short)


@app.post("/api/activities", dependencies=[Depends(require_dashboard)])
def add_activity(payload: activities.ManualActivityIn, session: Session = Depends(get_session)):
    return activities.add_manual_activity(session, payload)


class ActivityPatch(BaseModel):
    title: str | None = None
    exercise_type: activities.ExerciseType | None = None


@app.patch("/api/activities/{run_id}", dependencies=[Depends(require_dashboard)])
def update_activity(run_id: int, payload: ActivityPatch, session: Session = Depends(get_session)):
    return activities.update_activity(session, run_id, payload.title, payload.exercise_type)


@app.delete("/api/activities/{run_id}", dependencies=[Depends(require_dashboard)])
def delete_activity(run_id: int, session: Session = Depends(get_session)):
    return activities.delete_activity(session, run_id)


# read-only MCP server (MCP_TOKEN token); the path is exact, with or without a trailing slash
app.router.routes.append(Route("/mcp", endpoint=mcp_server.endpoint))
app.router.routes.append(Route("/mcp/", endpoint=mcp_server.endpoint))

class WebFiles(StaticFiles):
    """Dashboard files with "no-cache": the browser rechecks them at every opening (304 response if unchanged),
    so after an update it is not left with an old JS module and a new index.html, or vice versa."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


# the static dashboard must be mounted last, so it does not shadow /api
app.mount("/", WebFiles(directory=config.WEB_DIR, html=True), name="web")
