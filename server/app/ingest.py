"""Payload schemas and upsert/dedup logic, shared by API and importers."""
import json
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete
from sqlmodel import Session, select

from . import analysis
from .models import (RUN_TYPES, BestEffort, CadenceSample, HrSample, RoutePoint, Run, RunExtra, RunSource,
                     SpeedSample, utcnow)

DEDUP_WINDOW = timedelta(seconds=60)


def to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class HrIn(BaseModel):
    t: datetime
    bpm: int = Field(gt=20, lt=260)


class SpeedIn(BaseModel):
    t: datetime
    mps: float = Field(ge=0, lt=15)


class CadenceIn(BaseModel):
    t: datetime
    spm: float = Field(ge=0, lt=300)


# single metrics accepted in RunIn.extra_metrics (unit in the name)
EXTRA_KEYS = {
    "vo2_max", "sweat_loss_ml", "max_cadence", "max_speed_mps", "min_hr",
    "aerobic_threshold_bpm", "anaerobic_threshold_bpm", "resting_hr_bpm",
    "altitude_loss_m", "max_altitude_m", "min_altitude_m", "incline_distance_m", "decline_distance_m",
    "mean_power_w", "max_power_w",
}
# running technique (Myotest on the Samsung watch)
DYNAMICS_KEYS = {"asymmetry", "regularity", "stiffness", "undulation", "effective_contact_time", "effective_flight_time"}


class DynamicsIn(BaseModel):
    overall_score: int | None = None
    score_ratio: list[float] = []            # % of time per score 0, 1, 2
    samples: list[tuple[float, float, int | None]] = []   # (seconds from start, value, score)


class IntervalIn(BaseModel):
    """An exact interval of an interval workout (from the Samsung Health export)."""
    start: datetime
    end: datetime
    kind: str = Field(pattern="^(work|recovery|warmup|extra)$")
    distance_m: float | None = Field(None, ge=0)


class RouteIn(BaseModel):
    t: datetime
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    alt: float | None = None


class RunIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=200)
    source: str = "health_connect"
    start_time: datetime
    end_time: datetime
    exercise_type: str = "running"
    auto_detected: bool | None = None
    title: str | None = None
    distance_m: float | None = None
    calories: float | None = None
    elevation_gain_m: float | None = None
    steps: int | None = None
    avg_cadence: float | None = None         # steps/min as computed by the source; if missing, from the steps
    duration_s: float | None = None          # active time, if the source knows it
    avg_hr: float | None = None              # if the samples are missing
    max_hr: float | None = None
    hr: list[HrIn] = []
    speed: list[SpeedIn] = []
    cadence: list[CadenceIn] = []
    route: list[RouteIn] = []
    extra_metrics: dict[str, float] = {}
    dynamics: dict[str, DynamicsIn] = {}
    intervals: list[IntervalIn] = []         # exact intervals and recoveries; without them, they are detected from speed

    @field_validator("extra_metrics")
    @classmethod
    def _known_metrics(cls, v):
        return {k: x for k, x in v.items() if k in EXTRA_KEYS}

    @field_validator("dynamics")
    @classmethod
    def _known_dynamics(cls, v):
        return {k: x for k, x in v.items() if k in DYNAMICS_KEYS}


class IngestIn(BaseModel):
    runs: list[RunIn]


SCALARS = ["exercise_type", "auto_detected", "title", "distance_m", "calories", "elevation_gain_m",
           "steps", "avg_cadence", "duration_s", "avg_hr", "max_hr"]


def _find_existing(session: Session, r: RunIn, start: datetime, end: datetime) -> Run | None:
    src = session.exec(select(RunSource).where(RunSource.external_id == r.external_id)).first()
    if src:
        return session.get(Run, src.run_id)
    # same workout arrived from another source? Start AND end must match: a session
    # started and cancelled after a few seconds must not be merged with the real one starting right after.
    return session.exec(
        select(Run).where(Run.start_time >= start - DEDUP_WINDOW, Run.start_time <= start + DEDUP_WINDOW,
                          Run.end_time >= end - DEDUP_WINDOW, Run.end_time <= end + DEDUP_WINDOW)
    ).first()


def _has(session, model, run_id) -> bool:
    return session.exec(select(model.id).where(model.run_id == run_id).limit(1)).first() is not None


def upsert_run(session: Session, r: RunIn) -> tuple[Run, str]:
    """Inserts or updates a run. Returns (run, 'created'|'updated'|'merged')."""
    start, end = to_utc_naive(r.start_time), to_utc_naive(r.end_time)
    run = _find_existing(session, r, start, end)
    same_source_id = run is not None and session.exec(
        select(RunSource).where(RunSource.external_id == r.external_id)).first() is not None

    if run is None:
        run, status = Run(start_time=start, end_time=end), "created"
        session.add(run)
        session.flush()
    else:
        status = "updated" if same_source_id else "merged"

    # scalars: update from the same source => overwrites; merge => fills only the gaps
    for f in SCALARS:
        v = getattr(r, f)
        if f == "exercise_type" and status != "created" and (
                (v == "other" and run.exercise_type not in (None, "other"))
                or (v == "strength" and run.exercise_type == "workout")):
            continue        # the watch only says "other"/"weights": the more precise type stays (e.g. linked gym session)
        if v is not None and (same_source_id or status == "created" or getattr(run, f) is None):
            setattr(run, f, v)
    if status != "merged":
        run.start_time, run.end_time = start, end

    if not same_source_id:
        session.add(RunSource(run_id=run.id, source=r.source, external_id=r.external_id))

    # streams: same source => replaces; merge => adds only if that type was missing
    def put(model, items, build):
        if not items:
            return
        if _has(session, model, run.id):
            if not same_source_id:
                return
            session.exec(delete(model).where(model.run_id == run.id))
        session.add_all([build(i) for i in items])

    put(HrSample, r.hr, lambda h: HrSample(run_id=run.id, ts=to_utc_naive(h.t), bpm=h.bpm))
    put(SpeedSample, r.speed, lambda s: SpeedSample(run_id=run.id, ts=to_utc_naive(s.t), mps=s.mps))
    put(CadenceSample, r.cadence, lambda c: CadenceSample(run_id=run.id, ts=to_utc_naive(c.t), spm=c.spm))
    put(RoutePoint, r.route, lambda p: RoutePoint(run_id=run.id, ts=to_utc_naive(p.t),
                                                  lat=p.lat, lon=p.lon, alt=p.alt))
    _put_extra(session, run.id, r, overwrite=same_source_id or status == "created")
    session.flush()
    recompute(session, run)
    run.updated_at = utcnow()
    return run, status


def _put_extra(session: Session, run_id: int, r: RunIn, overwrite: bool):
    """Extra metrics: from the same source they are updated, from another source they fill only the missing ones."""
    if not r.extra_metrics and not r.dynamics and not r.intervals:
        return
    row = session.get(RunExtra, run_id) or RunExtra(run_id=run_id)
    data = json.loads(row.data or "{}")
    for key, new in (("metrics", r.extra_metrics), ("dynamics", {k: d.model_dump() for k, d in r.dynamics.items()})):
        cur = data.setdefault(key, {})
        for k, v in new.items():
            if overwrite or k not in cur:
                cur[k] = v
    if r.intervals:                          # exact data: replaces what was there
        data["intervals"] = [{"start": to_utc_naive(i.start).isoformat(), "end": to_utc_naive(i.end).isoformat(),
                              "kind": i.kind, "distance_m": i.distance_m} for i in r.intervals]
    row.data = json.dumps(data)
    session.add(row)


def run_extra(session: Session, run_id: int) -> dict:
    row = session.get(RunExtra, run_id)
    return json.loads(row.data) if row else {}


def recompute(session: Session, run: Run):
    """Recomputes the derived fields and the best efforts from the saved streams."""
    hr = session.exec(select(HrSample).where(HrSample.run_id == run.id)).all()
    if hr:
        run.avg_hr = sum(h.bpm for h in hr) / len(hr)
        run.max_hr = max(h.bpm for h in hr)
    if not run.duration_s:
        run.duration_s = (run.end_time - run.start_time).total_seconds()
    if run.avg_cadence is None and run.steps and run.duration_s:
        run.avg_cadence = run.steps / (run.duration_s / 60)

    route = session.exec(select(RoutePoint).where(RoutePoint.run_id == run.id)).all()
    speed = [] if route else session.exec(select(SpeedSample).where(SpeedSample.run_id == run.id)).all()
    run.has_route = len(route) >= 2
    pts = analysis.build_timeline(run.start_time, route=route, speed=speed,
                                  official_distance=run.distance_m)
    if not run.distance_m and pts:
        run.distance_m = pts[-1][1]

    session.exec(delete(BestEffort).where(BestEffort.run_id == run.id))
    if run.exercise_type not in RUN_TYPES:
        return                                   # no best efforts for walks & co.
    efforts = analysis.best_efforts(pts)
    for d, t in efforts.items():
        session.add(BestEffort(run_id=run.id, distance_m=d, time_s=t))
    # without streams: estimate from the average pace
    if not pts and run.distance_m and run.duration_s:
        for d in analysis.BEST_EFFORT_DISTANCES:
            if run.distance_m >= d:
                session.add(BestEffort(run_id=run.id, distance_m=d, estimated=True,
                                       time_s=run.duration_s * d / run.distance_m))


def ingest(session: Session, payload: IngestIn) -> dict:
    counts = {"created": 0, "updated": 0, "merged": 0}
    created = []
    for r in payload.runs:
        run, status = upsert_run(session, r)
        counts[status] += 1
        if status == "created":
            created.append(run)
    if created:
        # a watch workout that arrived after the end of a gym session: they get linked
        from .gym.service import relink_new_runs
        relink_new_runs(session, created)
        # the resting heart rate of those days leaves out the activity
        from .healthdata import resting
        session.flush()
        resting.recompute(session, resting.days_of([t for r in created for t in (r.start_time, r.end_time)]))
    session.commit()
    return counts
