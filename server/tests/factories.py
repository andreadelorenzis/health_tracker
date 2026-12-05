"""Generates synthetic runs: straight line northwards at a constant pace."""
from datetime import datetime, timedelta, timezone

M_PER_DEG_LAT = 111_195.0


def make_run(external_id="hc-1", start=None, km=5.0, pace_s=300, source="health_connect",
             with_route=True, with_hr=True, step_s=5):
    start = start or datetime(2026, 11, 2, 7, 0, tzinfo=timezone.utc)
    total_s = km * pace_s
    v = 1000 / pace_s
    n = int(total_s // step_s) + 1
    ts = [start + timedelta(seconds=i * step_s) for i in range(n)]
    run = {
        "external_id": external_id, "source": source,
        "start_time": start.isoformat(), "end_time": (start + timedelta(seconds=total_s)).isoformat(),
        "distance_m": km * 1000, "steps": int(total_s / 60 * 170), "calories": km * 70,
    }
    if with_route:
        run["route"] = [{"t": t.isoformat(), "lat": 45.0 + (i * step_s * v) / M_PER_DEG_LAT,
                         "lon": 9.0, "alt": 120.0} for i, t in enumerate(ts)]
    if with_hr:
        run["hr"] = [{"t": t.isoformat(), "bpm": 140 + (i % 20)} for i, t in enumerate(ts)]
    return run
