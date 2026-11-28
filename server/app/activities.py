"""Logica delle attività (corse e altri allenamenti), condivisa da route HTTP e tool dell'agente."""
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, true
from sqlmodel import Session, select

from . import analysis, config, intervals
from .errors import NotFound, ServiceError
from .ingest import RunIn, recompute, run_extra, upsert_run
from .models import (RUN_TYPES, BestEffort, CadenceSample, HrSample, RoutePoint, Run, RunExtra, RunSource,
                     SpeedSample, utcnow)
from .timeutil import iso, local, to_utc_naive

ExerciseType = Literal["running", "treadmill", "walking", "hiking", "cycling", "swimming",
                       "strength", "yoga", "elliptical", "workout", "other"]

IS_RUN = Run.exercise_type.in_(RUN_TYPES)


def visible(include_short: bool = False):
    """Condizione SQL: esclude le sessioni più corte di MIN_ACTIVITY_S (avviate e annullate)."""
    if include_short or config.MIN_ACTIVITY_S <= 0:
        return true()
    seconds = func.coalesce(Run.duration_s,
                            (func.julianday(Run.end_time) - func.julianday(Run.start_time)) * 86400)
    return seconds >= config.MIN_ACTIVITY_S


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
        "elevation_gain_m": r.elevation_gain_m, "avg_cadence": r.avg_cadence, "steps": r.steps,
        "has_route": r.has_route, "auto_detected": r.auto_detected,
    }


def get_run(session: Session, run_id: int) -> Run:
    run = session.get(Run, run_id)
    if not run:
        raise NotFound(f"Attività {run_id} non trovata")
    return run


# ---------- lettura ----------

def list_runs(session: Session, start: date | None = None, end: date | None = None,
              limit: int = 100, offset: int = 0, include_short: bool = False) -> dict:
    q = select(Run).where(IS_RUN, visible(include_short)).order_by(Run.start_time.desc())
    if start:
        q = q.where(Run.start_time >= datetime.combine(start, datetime.min.time()))
    if end:
        q = q.where(Run.start_time < datetime.combine(end + timedelta(days=1), datetime.min.time()))
    total = session.exec(select(func.count()).select_from(q.subquery())).one()
    runs = session.exec(q.offset(offset).limit(limit)).all()
    return {"total": total, "runs": [run_summary(r) for r in runs]}


def run_detail(session: Session, run_id: int, streams: bool = True) -> dict:
    """Dettaglio di un'attività. Con streams=False niente serie (FC, velocità, GPS): solo i riassunti."""
    run = get_run(session, run_id)
    hr = session.exec(select(HrSample).where(HrSample.run_id == run_id).order_by(HrSample.ts)).all()
    route = session.exec(select(RoutePoint).where(RoutePoint.run_id == run_id).order_by(RoutePoint.ts)).all()
    speed = session.exec(select(SpeedSample).where(SpeedSample.run_id == run_id).order_by(SpeedSample.ts)).all()
    efforts = session.exec(select(BestEffort).where(BestEffort.run_id == run_id)).all()
    sources = session.exec(select(RunSource.source).where(RunSource.run_id == run_id)).all()
    extra = run_extra(session, run_id)
    run_is_visible = session.exec(select(Run.id).where(Run.id == run_id, IS_RUN, visible())).first() is not None

    t0 = run.start_time
    pts = analysis.build_timeline(t0, route=route, speed=None if route else speed,
                                  official_distance=run.distance_m)
    cadence = session.exec(select(CadenceSample).where(CadenceSample.run_id == run_id).order_by(CadenceSample.ts)).all()
    rel = lambda rows, f: [((x.ts - t0).total_seconds(), getattr(x, f)) for x in rows]
    out = {
        **run_summary(run),
        "sources": sorted(set(sources)),
        "splits": analysis.splits(pts),
        "best_efforts": [{"distance_m": e.distance_m, "time_s": e.time_s, "estimated": e.estimated,
                          "rank": None if e.estimated or not run_is_visible else effort_rank(session, e)}
                         for e in sorted(efforts, key=lambda e: e.distance_m)],
        "extra_metrics": extra.get("metrics", {}),
        "dynamics": {k: _dynamics_summary(d, full=streams) for k, d in extra.get("dynamics", {}).items()},
        "intervals": intervals.run_intervals(t0, run.exercise_type in RUN_TYPES, extra.get("intervals"), pts,
                                             rel(speed, "mps"), rel(hr, "bpm"), rel(cadence, "spm")),
    }
    if not streams:
        return out
    if speed:
        speed_series = analysis.downsample([((s.ts - t0).total_seconds(), s.mps) for s in speed])
    else:
        speed_series = analysis.pace_series(pts)
    return {
        **out,
        "hr": analysis.downsample([((h.ts - t0).total_seconds(), h.bpm) for h in hr]),
        "speed": speed_series,
        "cadence": analysis.downsample(rel(cadence, "spm")),
        "route": analysis.downsample([(p.lat, p.lon) for p in route], 2000),
        "elevation": analysis.downsample(
            [((p.ts - t0).total_seconds(), p.alt) for p in route if p.alt is not None]),
    }


def effort_rank(session: Session, e: BestEffort) -> int:
    """Posizione del tempo tra tutte le corse (1 = record): quante corse hanno fatto meglio su quella distanza."""
    better = session.exec(select(func.count(func.distinct(BestEffort.run_id)))
                          .join(Run, Run.id == BestEffort.run_id)
                          .where(BestEffort.distance_m == e.distance_m, BestEffort.estimated == False,  # noqa: E712
                                 BestEffort.time_s < e.time_s, BestEffort.run_id != e.run_id, IS_RUN, visible())).one()
    return better + 1


def _dynamics_summary(d: dict, full: bool) -> dict:
    """Media e serie (ridotta) di una metrica di tecnica di corsa."""
    samples = d.get("samples") or []
    values = [v for _, v, _ in samples]
    out = {"overall_score": d.get("overall_score"), "score_ratio": d.get("score_ratio") or [],
           "mean": sum(values) / len(values) if values else None}
    if full:
        out["samples"] = analysis.downsample([(t, v) for t, v, _ in samples], 300)
    return out


def _bucket(d: date, period: str) -> date:
    if period == "week":
        return d - timedelta(days=d.weekday())
    if period == "month":
        return d.replace(day=1)
    return d.replace(month=1, day=1)


def stats_summary(session: Session, period: str = "week", count: int = 12) -> dict:
    """Totali per periodo (ultimi `count` periodi, inclusi quelli vuoti) + totali correnti. Solo corse."""
    runs = session.exec(select(Run).where(IS_RUN, visible())).all()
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


def stats_records(session: Session) -> dict:
    records = []
    for d in analysis.BEST_EFFORT_DISTANCES:
        best = session.exec(select(BestEffort, Run).join(Run, Run.id == BestEffort.run_id)
                            .where(BestEffort.distance_m == d, IS_RUN, visible())
                            .order_by(BestEffort.estimated, BestEffort.time_s)).first()
        if best:
            e, r = best
            records.append({"distance_m": d, "time_s": e.time_s, "estimated": e.estimated,
                            "run_id": r.id, "date": local(r.start_time).date().isoformat()})
    longest = session.exec(select(Run).where(IS_RUN, visible()).order_by(Run.distance_m.desc())).first()
    return {
        "best_efforts": records,
        "longest_run": run_summary(longest) if longest else None,
    }


def stats_trend(session: Session) -> list[dict]:
    runs = session.exec(select(Run).where(IS_RUN, visible()).order_by(Run.start_time)).all()
    return [{"id": r.id, "date": local(r.start_time).date().isoformat(),
             "distance_m": r.distance_m, "pace_s_per_km": pace(r.distance_m, r.duration_s),
             "avg_hr": r.avg_hr} for r in runs]


def list_activities(session: Session, start: date | None = None, end: date | None = None,
                    type: str | None = None, limit: int | None = None, include_short: bool = False) -> list[dict]:
    """Attività nell'intervallo di date locali [start, end], le più recenti prima."""
    q = select(Run).where(visible(include_short)).order_by(Run.start_time.desc())
    if start:
        q = q.where(Run.start_time >= to_utc_naive(datetime.combine(start, datetime.min.time())))
    if end:
        q = q.where(Run.start_time < to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time())))
    if type:
        q = q.where(Run.exercise_type == type)
    if limit:
        q = q.limit(limit)
    return [run_summary(r) for r in session.exec(q).all()]


def activity_types(session: Session, include_short: bool = False) -> dict:
    rows = session.exec(select(Run.exercise_type, func.count()).where(visible(include_short))
                        .group_by(Run.exercise_type)
                        .order_by(func.count().desc())).all()
    first = session.exec(select(func.min(Run.start_time))).first()
    return {"types": [{"type": t, "count": n} for t, n in rows], "first": iso(first)}


# ---------- scrittura ----------

class ManualActivityIn(BaseModel):
    """Attività inserita a mano (senza orologio)."""
    exercise_type: ExerciseType
    start_time: datetime = Field(description="Inizio; senza fuso = ora locale")
    duration_s: float = Field(gt=0, le=24 * 3600, description="Durata in secondi")
    distance_m: float | None = Field(None, ge=0, le=500_000)
    calories: float | None = Field(None, ge=0, le=20_000)
    avg_hr: float | None = Field(None, gt=20, lt=260)
    title: str | None = Field(None, max_length=200)

    @model_validator(mode="after")
    def _not_future(self):
        start = to_utc_naive(self.start_time)
        if start > utcnow() + timedelta(minutes=5):
            raise ValueError("L'attività non può iniziare nel futuro")
        return self


def add_manual_activity(session: Session, a: ManualActivityIn) -> dict:
    start = to_utc_naive(a.start_time)
    run, _ = upsert_run(session, RunIn(
        external_id=f"manual:{uuid.uuid4().hex}", source="manual",
        start_time=start, end_time=start + timedelta(seconds=a.duration_s),
        exercise_type=a.exercise_type, title=a.title, distance_m=a.distance_m,
        duration_s=a.duration_s, calories=a.calories, avg_hr=a.avg_hr,
    ))
    session.commit()
    return run_summary(run)


def update_activity(session: Session, run_id: int, title: str | None = None,
                    exercise_type: str | None = None) -> dict:
    run = get_run(session, run_id)
    if title is not None:
        run.title = title or None
    if exercise_type is not None:
        if exercise_type not in ExerciseType.__args__:
            raise ServiceError(f"Tipo di attività non valido: {exercise_type}")
        run.exercise_type = exercise_type
        recompute(session, run)                  # i best effort valgono solo per le corse
    run.updated_at = utcnow()
    session.add(run)
    session.commit()
    return run_summary(run)


def delete_activity(session: Session, run_id: int) -> dict:
    session.delete(get_run(session, run_id))
    session.commit()
    return {"deleted": run_id}


def activity_snapshot(session: Session, run_id: int) -> dict:
    """Copia completa (attività, fonti e stream) per poter annullare una cancellazione."""
    run = get_run(session, run_id)

    def rows(model):
        return [r.model_dump(mode="json", exclude={"id", "run_id"})
                for r in session.exec(select(model).where(model.run_id == run_id)).all()]
    extra = session.get(RunExtra, run_id)
    return {"run": run.model_dump(mode="json"), "sources": rows(RunSource),
            "hr": rows(HrSample), "speed": rows(SpeedSample), "cadence": rows(CadenceSample),
            "route": rows(RoutePoint), "extra": extra.data if extra else None}


def restore_activity(session: Session, snap: dict) -> dict:
    data = dict(snap["run"])
    if session.get(Run, data["id"]):
        data.pop("id")                           # id già riusato: la ripristiniamo con un id nuovo
    run = Run.model_validate(data)
    session.add(run)
    session.flush()
    taken = set(session.exec(select(RunSource.external_id).where(
        RunSource.external_id.in_([s["external_id"] for s in snap["sources"]]))).all())
    for s in snap["sources"]:
        if s["external_id"] not in taken:        # nel frattempo una sync può averla ricreata
            session.add(RunSource.model_validate({**s, "run_id": run.id}))
    for key, model in (("hr", HrSample), ("speed", SpeedSample), ("cadence", CadenceSample), ("route", RoutePoint)):
        session.add_all([model.model_validate({**r, "run_id": run.id}) for r in snap.get(key, [])])
    if snap.get("extra"):
        session.add(RunExtra(run_id=run.id, data=snap["extra"]))
    session.flush()
    recompute(session, run)
    session.commit()
    return run_summary(run)
