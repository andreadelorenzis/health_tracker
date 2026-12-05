from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlmodel import Session, select

from ..db import get_session
from ..deps import require_token
from ..timeutil import iso
from . import resting, service
from .models import Metric, SleepSession
from .service import ManualSleepIn, MetricPoint, SleepIn

router = APIRouter()


# ---------- sleep ----------

@router.get("/api/sleep")
def list_sleep(start: date | None = None, end: date | None = None, naps: bool = True,
               limit: int = Query(200, ge=1, le=2000), session: Session = Depends(get_session)):
    return {"sleep": service.list_sleep(session, start, end, naps, limit)}


@router.get("/api/sleep/summary")
def sleep_summary(days: int = Query(30, ge=1, le=366), session: Session = Depends(get_session)):
    return service.sleep_summary(session, days)


@router.post("/api/sleep", dependencies=[Depends(require_token)])
def add_sleep(payload: ManualSleepIn, session: Session = Depends(get_session)):
    row = service.add_manual_sleep(session, payload)
    session.commit()
    return row


@router.delete("/api/sleep/{sleep_id}", dependencies=[Depends(require_token)])
def delete_sleep(sleep_id: int, session: Session = Depends(get_session)):
    out = service.delete_manual_sleep(session, sleep_id)
    session.commit()
    return out


@router.get("/api/sleep/{sleep_id}")
def sleep_detail(sleep_id: int, session: Session = Depends(get_session)):
    return service.sleep_detail(session, sleep_id)


# ---------- metrics ----------

@router.get("/api/metrics")
def metrics(session: Session = Depends(get_session)):
    return {"metrics": service.metrics_overview(session)}


@router.get("/api/metrics/{metric}")
def metric_series(metric: str, start: date | None = None, end: date | None = None,
                  aggregate: str = "auto", fn: str | None = None, session: Session = Depends(get_session)):
    return service.metric_series(session, metric, start, end, aggregate, fn)


# ---------- raw data ----------

@router.get("/api/raw")
def raw_datasets(session: Session = Depends(get_session)):
    return {"datasets": service.raw_datasets(session)}


@router.get("/api/raw/{dataset}")
def raw_rows(dataset: str, limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
             session: Session = Depends(get_session)):
    return service.raw_rows(session, dataset, limit, offset)


# ---------- sync from the HealthSync app ----------

class SleepBatch(BaseModel):
    sessions: list[SleepIn] = Field(max_length=500)


@router.post("/api/ingest/sleep", dependencies=[Depends(require_token)])
def ingest_sleep(payload: SleepBatch, session: Session = Depends(get_session)):
    counts = {"created": 0, "updated": 0, "merged": 0}
    days = set()
    for s in payload.sessions:
        row, status = service.upsert_sleep(session, s)
        counts[status] += 1
        days |= resting.days_of([row.start_time, row.end_time])
    session.flush()
    resting.recompute(session, days)
    session.commit()
    return counts


class MetricsBatch(BaseModel):
    source: str = "samsung_health"
    points: list[MetricPoint] = Field(max_length=50_000)


@router.post("/api/ingest/metrics", dependencies=[Depends(require_token)])
def ingest_metrics(payload: MetricsBatch, session: Session = Depends(get_session)):
    """Key (metric, instant): re-sending the same points updates them, it does not duplicate them.
    For daily metrics (steps...) the instant is midnight of the local day, written as UTC."""
    rows = {(p.metric, service._utc(p.t)): p.value for p in payload.points}
    n = service.upsert_metrics(session, [{"metric": m, "ts": ts, "value": v, "source": payload.source}
                                         for (m, ts), v in rows.items()])
    if hr := [ts for (m, ts) in rows if m == "heart_rate"]:
        resting.recompute(session, resting.days_of(hr))
    session.commit()
    return {"received": len(payload.points), "stored": n}


@router.get("/api/ingest/last-sync-data", dependencies=[Depends(require_token)])
def last_sync_data(source: str = "samsung_health", session: Session = Depends(get_session)):
    """Latest data received from that source: the app reads from there onwards."""
    sleep = session.exec(select(func.max(SleepSession.end_time)).where(SleepSession.source == source)).first()
    rows = session.execute(select(Metric.metric, func.max(Metric.ts)).where(Metric.source == source)
                           .group_by(Metric.metric)).all()
    return {"source": source, "sleep": iso(sleep), "metrics": {m: iso(ts) for m, ts in rows}}
