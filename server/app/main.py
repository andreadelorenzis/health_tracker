import tempfile
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, UploadFile
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func
from sqlmodel import Session, select

from . import analysis, config, food
from .db import get_engine, get_session
from .deps import require_token
from .food.routes import router as food_router
from .ingest import IngestIn, ingest
from .models import RUN_TYPES, BestEffort, HrSample, RoutePoint, Run, RunSource, SpeedSample
from .timeutil import iso, local, to_utc_naive


def _warmup_food():
    try:
        from .food.search import get_encoder
        get_encoder()
    except Exception as e:
        print(f"[food] modello di embedding non caricato: {e}")


@asynccontextmanager
async def lifespan(_app):
    get_engine()
    if food.enabled():
        threading.Thread(target=_warmup_food, daemon=True).start()
    yield


app = FastAPI(title="Health Tracker", lifespan=lifespan)
app.include_router(food_router)


# ---------- utilità ----------

def pace(distance_m, duration_s):
    return duration_s * 1000 / distance_m if distance_m and duration_s else None


def run_summary(r: Run) -> dict:
    return {
        "id": r.id, "start_time": iso(r.start_time), "end_time": iso(r.end_time),
        "local_start": local(r.start_time).isoformat(),
        "exercise_type": r.exercise_type, "title": r.title,
        "distance_m": r.distance_m, "duration_s": r.duration_s,
        "pace_s_per_km": pace(r.distance_m, r.duration_s),
        "avg_hr": r.avg_hr, "max_hr": r.max_hr, "calories": r.calories,
        "elevation_gain_m": r.elevation_gain_m, "avg_cadence": r.avg_cadence,
        "has_route": r.has_route, "auto_detected": r.auto_detected,
    }


IS_RUN = Run.exercise_type.in_(RUN_TYPES)


# ---------- ingest (app Android) ----------

@app.post("/api/ingest/runs", dependencies=[Depends(require_token)])
def ingest_runs(payload: IngestIn, session: Session = Depends(get_session)):
    return ingest(session, payload)


@app.get("/api/ingest/last-sync", dependencies=[Depends(require_token)])
def last_sync(source: str = "health_connect", session: Session = Depends(get_session)):
    """Fine dell'ultima corsa ricevuta da quella fonte: l'app legge da qui in poi."""
    last = session.exec(
        select(func.max(Run.end_time)).join(RunSource, RunSource.run_id == Run.id)
        .where(RunSource.source == source)
    ).first()
    return {"source": source, "last_end_time": iso(last)}


# ---------- import storico ----------

@app.post("/api/import/samsung-export", dependencies=[Depends(require_token)])
def import_samsung(file: UploadFile, session: Session = Depends(get_session)):
    from .importers.samsung_export import import_export
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "export.zip"
        with path.open("wb") as f:
            while chunk := file.file.read(1 << 20):
                f.write(chunk)
        return import_export(session, path)


# ---------- dashboard ----------

@app.get("/api/config")
def get_config():
    return {"hr_max": config.HR_MAX, "timezone": str(config.LOCAL_TZ), "food_enabled": food.enabled()}


@app.get("/api/runs")
def list_runs(
    start: date | None = None, end: date | None = None,
    limit: int = Query(100, le=2000), offset: int = 0,
    session: Session = Depends(get_session),
):
    q = select(Run).where(IS_RUN).order_by(Run.start_time.desc())
    if start:
        q = q.where(Run.start_time >= datetime.combine(start, datetime.min.time()))
    if end:
        q = q.where(Run.start_time < datetime.combine(end + timedelta(days=1), datetime.min.time()))
    total = session.exec(select(func.count()).select_from(q.subquery())).one()
    runs = session.exec(q.offset(offset).limit(limit)).all()
    return {"total": total, "runs": [run_summary(r) for r in runs]}


@app.get("/api/runs/{run_id}")
def get_run(run_id: int, session: Session = Depends(get_session)):
    run = session.get(Run, run_id)
    if not run:
        raise HTTPException(404, "Corsa non trovata")
    hr = session.exec(select(HrSample).where(HrSample.run_id == run_id).order_by(HrSample.ts)).all()
    route = session.exec(select(RoutePoint).where(RoutePoint.run_id == run_id).order_by(RoutePoint.ts)).all()
    speed = session.exec(select(SpeedSample).where(SpeedSample.run_id == run_id).order_by(SpeedSample.ts)).all()
    efforts = session.exec(select(BestEffort).where(BestEffort.run_id == run_id)).all()
    sources = session.exec(select(RunSource.source).where(RunSource.run_id == run_id)).all()

    t0 = run.start_time
    pts = analysis.build_timeline(t0, route=route, speed=None if route else speed,
                                  official_distance=run.distance_m)
    if speed:
        speed_series = analysis.downsample([((s.ts - t0).total_seconds(), s.mps) for s in speed])
    else:
        speed_series = analysis.pace_series(pts)

    return {
        **run_summary(run),
        "sources": sorted(set(sources)),
        "hr": analysis.downsample([((h.ts - t0).total_seconds(), h.bpm) for h in hr]),
        "speed": speed_series,
        "route": analysis.downsample([(p.lat, p.lon) for p in route], 2000),
        "elevation": analysis.downsample(
            [((p.ts - t0).total_seconds(), p.alt) for p in route if p.alt is not None]),
        "splits": analysis.splits(pts),
        "best_efforts": [{"distance_m": e.distance_m, "time_s": e.time_s, "estimated": e.estimated}
                         for e in sorted(efforts, key=lambda e: e.distance_m)],
    }


def _bucket(d: date, period: str) -> date:
    if period == "week":
        return d - timedelta(days=d.weekday())
    if period == "month":
        return d.replace(day=1)
    return d.replace(month=1, day=1)


@app.get("/api/stats/summary")
def stats_summary(period: Literal["week", "month", "year"] = "week",
                  count: int = Query(12, ge=1, le=520),
                  session: Session = Depends(get_session)):
    """Totali per periodo (ultimi `count` periodi, inclusi quelli vuoti) + totali correnti. Solo corse."""
    runs = session.exec(select(Run).where(IS_RUN)).all()
    agg = defaultdict(lambda: {"distance_m": 0.0, "duration_s": 0.0, "runs": 0})
    for r in runs:
        b = agg[_bucket(local(r.start_time).date(), period)]
        b["distance_m"] += r.distance_m or 0
        b["duration_s"] += r.duration_s or 0
        b["runs"] += 1

    today = datetime.now(config.LOCAL_TZ).date()
    keys, cur = [], _bucket(today, period)
    for _ in range(count):
        keys.append(cur)
        cur = _bucket(cur - timedelta(days=1), period)
    buckets = [{"period_start": k.isoformat(), **agg[k],
                "pace_s_per_km": pace(agg[k]["distance_m"], agg[k]["duration_s"])}
               for k in reversed(keys)]

    def current(p):
        key = _bucket(today, p)
        out = {"distance_m": 0.0, "duration_s": 0.0, "runs": 0}
        for r in runs:
            if _bucket(local(r.start_time).date(), p) == key:
                out["distance_m"] += r.distance_m or 0
                out["duration_s"] += r.duration_s or 0
                out["runs"] += 1
        return out

    tot_d = sum(r.distance_m or 0 for r in runs)
    tot_t = sum(r.duration_s or 0 for r in runs)
    return {
        "period": period, "buckets": buckets,
        "current": {p: current(p) for p in ("week", "month", "year")},
        "all_time": {"distance_m": tot_d, "duration_s": tot_t, "runs": len(runs),
                     "pace_s_per_km": pace(tot_d, tot_t)},
    }


@app.get("/api/stats/records")
def stats_records(session: Session = Depends(get_session)):
    records = []
    for d in analysis.BEST_EFFORT_DISTANCES:
        best = session.exec(select(BestEffort, Run).join(Run, Run.id == BestEffort.run_id)
                            .where(BestEffort.distance_m == d, IS_RUN)
                            .order_by(BestEffort.estimated, BestEffort.time_s)).first()
        if best:
            e, r = best
            records.append({"distance_m": d, "time_s": e.time_s, "estimated": e.estimated,
                            "run_id": r.id, "date": local(r.start_time).date().isoformat()})
    longest = session.exec(select(Run).where(IS_RUN).order_by(Run.distance_m.desc())).first()
    return {
        "best_efforts": records,
        "longest_run": run_summary(longest) if longest else None,
    }


@app.get("/api/stats/trend")
def stats_trend(session: Session = Depends(get_session)):
    """Una riga per corsa (ordine cronologico) per i grafici di andamento."""
    runs = session.exec(select(Run).where(IS_RUN).order_by(Run.start_time)).all()
    return [{"id": r.id, "date": local(r.start_time).date().isoformat(),
             "distance_m": r.distance_m, "pace_s_per_km": pace(r.distance_m, r.duration_s),
             "avg_hr": r.avg_hr} for r in runs]


# ---------- attività (tutti i tipi) ----------

@app.get("/api/activities")
def list_activities(
    start: date | None = None, end: date | None = None, type: str | None = None,
    session: Session = Depends(get_session),
):
    """Tutte le attività nell'intervallo di date locali [start, end], le più recenti prima.

    Le aggregazioni per giorno/settimana/mese le fa la dashboard: i dati sono pochi.
    """
    q = select(Run).order_by(Run.start_time.desc())
    if start:
        q = q.where(Run.start_time >= to_utc_naive(datetime.combine(start, datetime.min.time())))
    if end:
        q = q.where(Run.start_time < to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time())))
    if type:
        q = q.where(Run.exercise_type == type)
    return {"activities": [run_summary(r) for r in session.exec(q).all()]}


@app.get("/api/activities/types")
def activity_types(session: Session = Depends(get_session)):
    """Tipi di attività presenti nei dati, per il filtro della dashboard."""
    rows = session.exec(select(Run.exercise_type, func.count()).group_by(Run.exercise_type)
                        .order_by(func.count().desc())).all()
    first = session.exec(select(func.min(Run.start_time))).first()
    return {"types": [{"type": t, "count": n} for t, n in rows], "first": iso(first)}


# la dashboard statica va montata per ultima, così non oscura /api
app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
