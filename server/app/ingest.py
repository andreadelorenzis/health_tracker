"""Schema dei payload e logica di upsert/dedup, condivisa da API e importer."""
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlmodel import Session, select

from . import analysis
from .models import RUN_TYPES, BestEffort, HrSample, RoutePoint, Run, RunSource, SpeedSample, utcnow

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
    avg_cadence: float | None = None         # passi/min come lo calcola la fonte; se manca, dai passi
    duration_s: float | None = None          # tempo attivo, se la fonte lo conosce
    avg_hr: float | None = None              # se mancano i campioni
    max_hr: float | None = None
    hr: list[HrIn] = []
    speed: list[SpeedIn] = []
    route: list[RouteIn] = []


class IngestIn(BaseModel):
    runs: list[RunIn]


SCALARS = ["exercise_type", "auto_detected", "title", "distance_m", "calories", "elevation_gain_m",
           "steps", "avg_cadence", "duration_s", "avg_hr", "max_hr"]


def _find_existing(session: Session, r: RunIn, start: datetime, end: datetime) -> Run | None:
    src = session.exec(select(RunSource).where(RunSource.external_id == r.external_id)).first()
    if src:
        return session.get(Run, src.run_id)
    # stesso allenamento arrivato da un'altra fonte? Devono coincidere inizio E fine: una sessione
    # avviata e annullata dopo pochi secondi non va fusa con quella vera che parte subito dopo.
    return session.exec(
        select(Run).where(Run.start_time >= start - DEDUP_WINDOW, Run.start_time <= start + DEDUP_WINDOW,
                          Run.end_time >= end - DEDUP_WINDOW, Run.end_time <= end + DEDUP_WINDOW)
    ).first()


def _has(session, model, run_id) -> bool:
    return session.exec(select(model.id).where(model.run_id == run_id).limit(1)).first() is not None


def upsert_run(session: Session, r: RunIn) -> tuple[Run, str]:
    """Inserisce o aggiorna una corsa. Ritorna (run, 'created'|'updated'|'merged')."""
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

    # scalari: aggiornamento dalla stessa fonte => sovrascrive; merge => riempie solo i vuoti
    for f in SCALARS:
        v = getattr(r, f)
        if v is not None and (same_source_id or status == "created" or getattr(run, f) is None):
            setattr(run, f, v)
    if status != "merged":
        run.start_time, run.end_time = start, end

    if not same_source_id:
        session.add(RunSource(run_id=run.id, source=r.source, external_id=r.external_id))

    # stream: stessa fonte => sostituisce; merge => aggiunge solo se mancava quel tipo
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
    put(RoutePoint, r.route, lambda p: RoutePoint(run_id=run.id, ts=to_utc_naive(p.t),
                                                  lat=p.lat, lon=p.lon, alt=p.alt))
    session.flush()
    recompute(session, run)
    run.updated_at = utcnow()
    return run, status


def recompute(session: Session, run: Run):
    """Ricalcola i campi derivati e i best effort a partire dagli stream salvati."""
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
        return                                   # niente best effort per camminate & co.
    efforts = analysis.best_efforts(pts)
    for d, t in efforts.items():
        session.add(BestEffort(run_id=run.id, distance_m=d, time_s=t))
    # senza stream: stima dal passo medio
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
        # un allenamento dell'orologio arrivato dopo la fine di una sessione di palestra: si collegano
        from .gym.service import relink_new_runs
        relink_new_runs(session, created)
    session.commit()
    return counts
