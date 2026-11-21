"""Logica di sonno, metriche e dati grezzi: usata da route, importer, sincronizzazione e tool dell'assistente."""
import json
import statistics
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import delete, func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, select

from .. import config
from ..errors import NotFound, ServiceError
from ..timeutil import iso, local, to_utc_naive
from .catalog import CATEGORIES, info
from .models import Metric, RawRecord, SleepSession, SleepStage

STAGES = ("awake", "light", "deep", "rem")
DEDUP_WINDOW = timedelta(seconds=60)
CHUNK = 5000


# ---------- sonno ----------

class StageIn(BaseModel):
    start: datetime
    end: datetime
    stage: Literal["awake", "light", "deep", "rem"]


class SleepIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=200)
    source: str = "samsung_health"
    start_time: datetime
    end_time: datetime
    duration_min: float | None = Field(None, ge=0, le=24 * 60)
    efficiency: float | None = Field(None, ge=0, le=100)
    score: float | None = Field(None, ge=0, le=100)
    is_nap: bool | None = None
    mental_recovery: float | None = None
    physical_recovery: float | None = None
    cycles: int | None = None
    stages: list[StageIn] = []


def _utc(dt: datetime) -> datetime:
    """Datetime con fuso -> UTC naive; senza fuso = già UTC (come nei payload di sincronizzazione)."""
    return dt if dt.tzinfo is None else to_utc_naive(dt)


def looks_like_nap(start: datetime, end: datetime) -> bool:
    """Sonno breve che inizia di giorno."""
    return (end - start) < timedelta(hours=3) and 9 <= local(start).hour < 20


def upsert_sleep(session: Session, s: SleepIn) -> tuple[SleepSession, str]:
    """Inserisce o aggiorna un sonno. Ritorna (sessione, 'created'|'updated'|'merged')."""
    start, end = _utc(s.start_time), _utc(s.end_time)
    if end <= start:
        raise ServiceError("Il sonno deve finire dopo l'inizio")
    row = session.exec(select(SleepSession).where(SleepSession.external_id == s.external_id)).first()
    status = "updated"
    if row is None:
        # lo stesso sonno arrivato da un'altra fonte (export e sincronizzazione)?
        row = session.exec(select(SleepSession).where(
            SleepSession.start_time >= start - DEDUP_WINDOW, SleepSession.start_time <= start + DEDUP_WINDOW,
            SleepSession.end_time >= end - DEDUP_WINDOW, SleepSession.end_time <= end + DEDUP_WINDOW)).first()
        status = "merged" if row else "created"
    if row is None:
        row = SleepSession(start_time=start, end_time=end, source=s.source, external_id=s.external_id)
    merged = status == "merged"
    if not merged:
        row.start_time, row.end_time = start, end
    for f in ("duration_min", "efficiency", "score", "mental_recovery", "physical_recovery", "cycles"):
        v = getattr(s, f)
        if v is not None and (not merged or getattr(row, f) is None):
            setattr(row, f, v)
    session.add(row)
    session.flush()

    has_stages = session.exec(select(SleepStage.id).where(SleepStage.session_id == row.id).limit(1)).first()
    if s.stages and not (merged and has_stages):
        session.exec(delete(SleepStage).where(SleepStage.session_id == row.id))
        minutes = dict.fromkeys(STAGES, 0.0)
        for st in s.stages:
            a, b = _utc(st.start), _utc(st.end)
            if b > a:
                session.add(SleepStage(session_id=row.id, start_time=a, end_time=b, stage=st.stage))
                minutes[st.stage] += (b - a).total_seconds() / 60
        for k, v in minutes.items():
            setattr(row, f"{k}_min", round(v, 1))
    if row.duration_min is None:
        asleep = row.light_min + row.deep_min + row.rem_min
        row.duration_min = round(asleep or (row.end_time - row.start_time).total_seconds() / 60, 1)
    if not merged:
        row.is_nap = s.is_nap if s.is_nap is not None else looks_like_nap(row.start_time, row.end_time)
    session.add(row)
    return row, status


class ManualSleepIn(BaseModel):
    """Sonno scritto a mano: orari locali, niente fasi."""
    start: datetime
    end: datetime
    is_nap: bool | None = None
    awake_min: float = Field(0, ge=0, le=12 * 60)      # minuti svegli a letto


def add_manual_sleep(session: Session, s: ManualSleepIn) -> dict:
    start, end = to_utc_naive(s.start), to_utc_naive(s.end)
    if end <= start:
        raise ServiceError("Il sonno deve finire dopo l'inizio")
    if end - start > timedelta(hours=20):
        raise ServiceError("Un sonno non può durare più di 20 ore")
    if end > to_utc_naive(datetime.now(config.LOCAL_TZ)) + timedelta(minutes=5):
        raise ServiceError("Il sonno non può finire nel futuro")
    clash = session.exec(select(SleepSession).where(SleepSession.start_time < end, SleepSession.end_time > start)).first()
    if clash:
        raise ServiceError(f"Si sovrappone a un sonno già registrato ({local(clash.start_time):%d/%m %H:%M}–{local(clash.end_time):%H:%M})")
    bed = (end - start).total_seconds() / 60
    if s.awake_min >= bed:
        raise ServiceError("I minuti svegli superano il tempo a letto")
    row = SleepSession(start_time=start, end_time=end, source="manual", external_id=f"manual:{uuid.uuid4().hex}",
                       duration_min=round(bed - s.awake_min, 1), awake_min=s.awake_min,
                       efficiency=round((bed - s.awake_min) / bed * 100, 1) if s.awake_min else None,
                       is_nap=s.is_nap if s.is_nap is not None else looks_like_nap(start, end))
    session.add(row)
    session.flush()
    return sleep_dict(row)


def delete_manual_sleep(session: Session, sleep_id: int) -> dict:
    """Solo i sonni scritti a mano: quelli dell'orologio tornerebbero alla prossima sincronizzazione."""
    s = session.get(SleepSession, sleep_id)
    if not s:
        raise NotFound(f"Sonno {sleep_id} non trovato")
    if s.source != "manual":
        raise ServiceError("Si possono cancellare solo i sonni inseriti a mano")
    session.delete(s)
    return {"deleted": sleep_id}


def restore_manual_sleep(session: Session, snap: dict) -> dict:
    """Annulla la cancellazione di un sonno manuale (l'assistente)."""
    data = dict(snap)
    if session.get(SleepSession, data["id"]):
        data.pop("id")
    row = SleepSession.model_validate(data)
    session.add(row)
    session.flush()
    return sleep_dict(row)


def sleep_dict(s: SleepSession) -> dict:
    return {
        "id": s.id, "start_time": iso(s.start_time), "end_time": iso(s.end_time),
        "local_start": local(s.start_time).isoformat(), "local_end": local(s.end_time).isoformat(),
        "night": local(s.end_time).date().isoformat(),      # giorno del risveglio
        "duration_min": s.duration_min,
        "in_bed_min": round((s.end_time - s.start_time).total_seconds() / 60, 1),
        "efficiency": s.efficiency, "score": s.score, "is_nap": s.is_nap,
        "awake_min": s.awake_min, "light_min": s.light_min, "deep_min": s.deep_min, "rem_min": s.rem_min,
        "mental_recovery": s.mental_recovery, "physical_recovery": s.physical_recovery,
        "cycles": s.cycles, "source": s.source,
    }


def _local_day_bounds(start: date | None, end: date | None):
    lo = to_utc_naive(datetime.combine(start, datetime.min.time())) if start else None
    hi = to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time())) if end else None
    return lo, hi


def list_sleep(session: Session, start: date | None = None, end: date | None = None,
               include_naps: bool = True, limit: int | None = 200) -> list[dict]:
    """Sonni che finiscono nei giorni locali [start, end], i più recenti prima."""
    lo, hi = _local_day_bounds(start, end)
    q = select(SleepSession).order_by(SleepSession.end_time.desc())
    if lo:
        q = q.where(SleepSession.end_time >= lo)
    if hi:
        q = q.where(SleepSession.end_time < hi)
    if not include_naps:
        q = q.where(SleepSession.is_nap == False)  # noqa: E712
    if limit:
        q = q.limit(limit)
    return [sleep_dict(s) for s in session.exec(q).all()]


def sleep_detail(session: Session, sleep_id: int) -> dict:
    s = session.get(SleepSession, sleep_id)
    if not s:
        raise NotFound(f"Sonno {sleep_id} non trovato")
    stages = session.exec(select(SleepStage).where(SleepStage.session_id == sleep_id)
                          .order_by(SleepStage.start_time)).all()
    return {**sleep_dict(s), "stages": [
        {"stage": st.stage, "start_min": round((st.start_time - s.start_time).total_seconds() / 60, 2),
         "end_min": round((st.end_time - s.start_time).total_seconds() / 60, 2)} for st in stages]}


def _clock_minutes(dt_local: datetime, evening: bool) -> float:
    """Minuti dalla mezzanotte; per l'ora di addormentamento le ore dopo mezzanotte valgono 24+."""
    m = dt_local.hour * 60 + dt_local.minute
    return m + 24 * 60 if evening and m < 12 * 60 else m


def _clock(minutes: float | None) -> str | None:
    if minutes is None:
        return None
    m = int(round(minutes)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def sleep_summary(session: Session, days: int = 30) -> dict:
    """Una riga per notte (giorno del risveglio), medie a 7 e 30 notti e regolarità degli orari."""
    today = datetime.now(config.LOCAL_TZ).date()
    first = today - timedelta(days=days - 1)
    rows = list_sleep(session, first, today, limit=None)
    by_night: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_night[r["night"]].append(r)

    nights = []
    for n in range(days):
        day = (first + timedelta(days=n)).isoformat()
        main = [r for r in by_night.get(day, []) if not r["is_nap"]]
        naps = [r for r in by_night.get(day, []) if r["is_nap"]]
        night = {"date": day, "duration_min": None, "bedtime": None, "wake_time": None, "score": None,
                 "efficiency": None, **{f"{s}_min": 0.0 for s in STAGES},
                 "naps": len(naps), "nap_min": round(sum(r["duration_min"] or 0 for r in naps), 1),
                 "session_ids": [r["id"] for r in main]}
        if main:
            longest = max(main, key=lambda r: r["duration_min"] or 0)
            start = min(datetime.fromisoformat(r["local_start"]) for r in main)
            end = max(datetime.fromisoformat(r["local_end"]) for r in main)
            night.update(duration_min=round(sum(r["duration_min"] or 0 for r in main), 1),
                         bedtime=start.strftime("%H:%M"), wake_time=end.strftime("%H:%M"),
                         score=longest["score"], efficiency=longest["efficiency"],
                         _bed=_clock_minutes(start, True), _wake=_clock_minutes(end, False),
                         **{f"{s}_min": round(sum(r[f"{s}_min"] for r in main), 1) for s in STAGES})
        nights.append(night)

    def stats(last_n: int) -> dict:
        sel = [n for n in nights[-last_n:] if n["duration_min"]]
        if not sel:
            return {"nights": 0}
        beds, wakes = [n["_bed"] for n in sel], [n["_wake"] for n in sel]
        scores = [n["score"] for n in sel if n["score"] is not None]
        return {
            "nights": len(sel),
            "duration_min": round(statistics.fmean(n["duration_min"] for n in sel), 1),
            "deep_min": round(statistics.fmean(n["deep_min"] for n in sel), 1),
            "rem_min": round(statistics.fmean(n["rem_min"] for n in sel), 1),
            "score": round(statistics.fmean(scores), 1) if scores else None,
            "bedtime": _clock(statistics.fmean(beds)), "wake_time": _clock(statistics.fmean(wakes)),
            # deviazione standard degli orari, in minuti: più è bassa, più gli orari sono regolari
            "bedtime_spread_min": round(statistics.pstdev(beds), 0) if len(beds) > 1 else None,
            "wake_spread_min": round(statistics.pstdev(wakes), 0) if len(wakes) > 1 else None,
        }
    out = {"avg_7": stats(7), "avg_30": stats(min(30, days)), "nights": nights}
    for n in nights:
        n.pop("_bed", None)
        n.pop("_wake", None)
    last = next((n for n in reversed(nights) if n["duration_min"]), None)
    out["last_night"] = last
    return out


# ---------- metriche ----------

class MetricPoint(BaseModel):
    metric: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9_]+$")
    t: datetime
    value: float


def upsert_metrics(session: Session, rows: list[dict]) -> int:
    """rows: dict con metric, ts (UTC naive), value, source. Chiave (metric, ts): un nuovo valore sostituisce il vecchio."""
    if not rows:
        return 0
    stmt = sqlite_insert(Metric)
    stmt = stmt.on_conflict_do_update(index_elements=["metric", "ts"],
                                      set_={"value": stmt.excluded.value, "source": stmt.excluded.source})
    for i in range(0, len(rows), CHUNK):
        session.execute(stmt, rows[i:i + CHUNK])
    return len(rows)


def metrics_overview(session: Session) -> list[dict]:
    """Metriche presenti nei dati, con conteggio, intervallo e ultimo valore."""
    rows = session.execute(select(Metric.metric, func.count(), func.min(Metric.ts), func.max(Metric.ts))
                           .group_by(Metric.metric)).all()
    out = []
    for key, count, first, last in rows:
        m = info(key)
        last_value = session.execute(select(Metric.value).where(Metric.metric == key, Metric.ts == last)).scalar()
        out.append({"metric": key, "label": m.label, "unit": m.unit, "category": m.category, "agg": m.agg,
                    "daily": m.daily, "decimals": m.decimals, "count": count,
                    "first": iso(first), "last": iso(last), "last_value": last_value})
    out.sort(key=lambda x: (CATEGORIES.index(x["category"]) if x["category"] in CATEGORIES else 99, x["label"]))
    return out


_AGG = {
    "avg": statistics.fmean, "sum": sum, "max": max, "min": min, "last": lambda v: v[-1],
}


def metric_series(session: Session, metric: str, start: date | None = None, end: date | None = None,
                  aggregate: str = "auto", fn: str | None = None) -> dict:
    """Serie di una metrica nei giorni locali [start, end] (default: ultimi 30 giorni).

    aggregate: raw | hour | day | auto. fn: avg | sum | max | min | last (default: quella del catalogo).
    """
    m = info(metric)
    fn = fn or m.agg
    if fn not in _AGG:
        raise ServiceError(f"Aggregazione non valida: {fn}")
    today = datetime.now(config.LOCAL_TZ).date()
    end = end or today
    start = start or end - timedelta(days=29)
    if start > end:
        raise ServiceError("L'inizio dell'intervallo è dopo la fine")
    if m.daily:                                   # ts = giorno locale scritto come UTC
        lo = datetime.combine(start, datetime.min.time())
        hi = datetime.combine(end + timedelta(days=1), datetime.min.time())
    else:
        lo, hi = _local_day_bounds(start, end)
    rows = session.execute(select(Metric.ts, Metric.value).where(Metric.metric == metric, Metric.ts >= lo,
                                                                 Metric.ts < hi).order_by(Metric.ts)).all()
    if aggregate == "auto":
        aggregate = "day" if m.daily or (end - start).days >= 2 else "hour" if len(rows) > 600 else "raw"
    if aggregate not in ("raw", "hour", "day"):
        raise ServiceError(f"Raggruppamento non valido: {aggregate}")

    if aggregate == "raw":
        points = [{"t": iso(ts) if not m.daily else ts.date().isoformat(), "v": v} for ts, v in rows]
    else:
        buckets: dict[str, list[float]] = defaultdict(list)
        for ts, v in rows:
            if m.daily:
                key = ts.date().isoformat()
            else:
                lt = local(ts)
                key = lt.date().isoformat() if aggregate == "day" else lt.strftime("%Y-%m-%dT%H:00")
            buckets[key].append(v)
        points = [{"t": k, "v": round(_AGG[fn](vals), 3), "min": min(vals), "max": max(vals), "n": len(vals)}
                  for k, vals in buckets.items()]
    values = [p["v"] for p in points]
    return {
        "metric": metric, "label": m.label, "unit": m.unit, "category": m.category, "decimals": m.decimals,
        "daily": m.daily, "aggregate": aggregate, "fn": fn,
        "start": start.isoformat(), "end": end.isoformat(), "points": points,
        "stats": {"count": len(rows), "min": min(values), "max": max(values),
                  "avg": round(statistics.fmean(values), 3), "last": values[-1]} if values else {"count": 0},
    }


# ---------- dati grezzi ----------

def upsert_raw(session: Session, rows: list[dict]) -> int:
    if not rows:
        return 0
    stmt = sqlite_insert(RawRecord)
    stmt = stmt.on_conflict_do_update(index_elements=["dataset", "external_id"],
                                      set_={"data": stmt.excluded.data, "start_time": stmt.excluded.start_time})
    for i in range(0, len(rows), CHUNK):
        session.execute(stmt, rows[i:i + CHUNK])
    return len(rows)


def raw_datasets(session: Session) -> list[dict]:
    rows = session.execute(select(RawRecord.dataset, func.count(), func.min(RawRecord.start_time),
                                  func.max(RawRecord.start_time)).group_by(RawRecord.dataset)
                           .order_by(RawRecord.dataset)).all()
    return [{"dataset": d, "count": n, "first": iso(a), "last": iso(b)} for d, n, a, b in rows]


def raw_rows(session: Session, dataset: str, limit: int = 50, offset: int = 0) -> dict:
    total = session.execute(select(func.count()).where(RawRecord.dataset == dataset)).scalar() or 0
    if not total:
        raise NotFound(f"Dataset '{dataset}' non trovato")
    rows = session.exec(select(RawRecord).where(RawRecord.dataset == dataset)
                        .order_by(RawRecord.start_time.desc(), RawRecord.id.desc()).offset(offset).limit(limit)).all()
    return {"dataset": dataset, "total": total,
            "rows": [{"start_time": iso(r.start_time), **json.loads(r.data)} for r in rows]}
