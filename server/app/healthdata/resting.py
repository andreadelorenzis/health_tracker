"""Daily resting heart rate and heart rate during sleep, computed from the minute-by-minute heart rate.

The Samsung Health export has no daily resting heart rate series, and the automatic sync sends only the raw heart
rate. For each local day:
- resting_hr: the lowest average over WINDOW consecutive samples (at most WINDOW_SPAN apart) while awake, i.e.
  outside sleep (naps included), activities and gym sessions (with a margin after them, while the heart rate comes
  down). Needs MIN_AWAKE samples in the day, otherwise the day stays empty;
- sleeping_hr: the average heart rate during the main sleep that ends that day (wake-up day). The export already
  has this metric: computed values never replace values from another source.
Both are daily metrics (ts = local midnight) with source "computed".
"""
import statistics
import threading
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from sqlmodel import Session, select

from .. import config
from ..models import Run
from ..timeutil import local, to_utc_naive
from .models import Metric, SleepSession

SOURCE = "computed"
WINDOW = 5
WINDOW_SPAN = timedelta(minutes=10)
MIN_AWAKE = 180
BEFORE_ACTIVITY = timedelta(minutes=2)
AFTER_ACTIVITY = timedelta(minutes=20)
MIN_SLEEP_SAMPLES = 20


def _today() -> date:
    return datetime.now(config.LOCAL_TZ).date()


def _bounds(d: date) -> tuple[datetime, datetime]:
    return (to_utc_naive(datetime.combine(d, datetime.min.time())),
            to_utc_naive(datetime.combine(d + timedelta(days=1), datetime.min.time())))


def _busy(session: Session, lo: datetime, hi: datetime) -> list[tuple[datetime, datetime]]:
    """Intervals that are not «awake at rest»: sleep, activities, gym sessions (with their margins)."""
    out = [(s.start_time, s.end_time) for s in session.exec(
        select(SleepSession).where(SleepSession.start_time < hi, SleepSession.end_time > lo)).all()]
    margin_lo, margin_hi = lo - AFTER_ACTIVITY, hi + BEFORE_ACTIVITY
    out += [(r.start_time - BEFORE_ACTIVITY, r.end_time + AFTER_ACTIVITY) for r in session.exec(
        select(Run).where(Run.start_time < margin_hi, Run.end_time > margin_lo)).all()]
    from ..gym.models import WorkoutSession
    out += [(w.started_at - BEFORE_ACTIVITY, (w.ended_at or w.started_at) + AFTER_ACTIVITY) for w in session.exec(
        select(WorkoutSession).where(WorkoutSession.started_at < margin_hi, WorkoutSession.status != "discarded")).all()
        if (w.ended_at or w.started_at) + AFTER_ACTIVITY > lo]
    return sorted(out)


def lowest_window(samples: list[tuple[datetime, float]]) -> float | None:
    """Lowest average over WINDOW consecutive samples that fit in WINDOW_SPAN (samples sorted by time)."""
    best = None
    for i in range(len(samples) - WINDOW + 1):
        chunk = samples[i:i + WINDOW]
        if chunk[-1][0] - chunk[0][0] > WINDOW_SPAN:
            continue
        avg = statistics.fmean(v for _, v in chunk)
        best = avg if best is None else min(best, avg)
    return best


def resting_hr(session: Session, d: date) -> float | None:
    lo, hi = _bounds(d)
    rows = session.exec(select(Metric.ts, Metric.value).where(Metric.metric == "heart_rate", Metric.ts >= lo,
                                                              Metric.ts < hi).order_by(Metric.ts)).all()
    busy = _busy(session, lo, hi)
    awake = [(ts, v) for ts, v in rows if 25 < v < 220 and not any(a <= ts <= b for a, b in busy)]
    if len(awake) < MIN_AWAKE:
        return None
    v = lowest_window(awake)
    return round(v, 1) if v is not None else None


def sleeping_hr(session: Session, d: date) -> float | None:
    lo, hi = _bounds(d)
    main = [s for s in session.exec(select(SleepSession).where(SleepSession.is_nap == False,  # noqa: E712
                                                               SleepSession.end_time >= lo,
                                                               SleepSession.end_time < hi)).all()]
    values = []
    for s in main:
        values += session.exec(select(Metric.value).where(Metric.metric == "heart_rate", Metric.ts >= s.start_time,
                                                          Metric.ts <= s.end_time)).all()
    values = [v for v in values if 25 < v < 220]
    return round(statistics.fmean(values), 1) if len(values) >= MIN_SLEEP_SAMPLES else None


def recompute(session: Session, days: Iterable[date]) -> int:
    """Computes (again) the two metrics of the given local days. Does not commit. Returns how many values it wrote."""
    from .service import upsert_metrics
    today = _today()
    rows, stale = [], []
    for d in sorted(set(days)):
        if d > today:
            continue
        ts = datetime.combine(d, datetime.min.time())
        for metric, fn in (("resting_hr", resting_hr), ("sleeping_hr", sleeping_hr)):
            old = session.exec(select(Metric).where(Metric.metric == metric, Metric.ts == ts)).first()
            if old is not None and old.source != SOURCE:
                continue                                  # a value from the watch or the export wins
            v = fn(session, d)
            if v is not None:
                rows.append({"metric": metric, "ts": ts, "value": v, "source": SOURCE})
            elif old is not None:
                stale.append(old)                         # e.g. the day turned out to be all sleep and activity
    for old in stale:
        session.delete(old)
    return upsert_metrics(session, rows)


def typical(session: Session, days: int = 14) -> float | None:
    """Median resting heart rate of the last `days` days (for the Karvonen zones), or None."""
    since = datetime.combine(_today() - timedelta(days=days), datetime.min.time())
    vals = session.exec(select(Metric.value).where(Metric.metric == "resting_hr", Metric.ts >= since)).all()
    return round(statistics.median(vals)) if len(vals) >= 3 else None


def days_of(timestamps: Iterable[datetime]) -> set[date]:
    """Local days of naive UTC instants."""
    return {local(ts).date() for ts in timestamps}


def missing_days(session: Session) -> set[date]:
    """Days with heart rate data but no computed resting heart rate (first start, export imports)."""
    have = {ts.date() for ts in session.exec(select(Metric.ts).where(Metric.metric == "resting_hr")).all()}
    hr_days = set()
    for (ts,) in session.execute(select(Metric.ts).where(Metric.metric == "heart_rate")).all():
        hr_days.add(local(ts).date())
    today = _today()
    return {d for d in hr_days if d not in have or d >= today - timedelta(days=1)}


def backfill(session: Session) -> int:
    n = recompute(session, missing_days(session))
    session.commit()
    return n


def start_backfill() -> None:
    def run():
        from ..db import get_engine
        try:
            with Session(get_engine()) as s:
                n = backfill(s)
            if n:
                print(f"[health] FC a riposo calcolata: {n} valori", flush=True)
        except Exception as e:
            print(f"[health] calcolo FC a riposo non riuscito: {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()
