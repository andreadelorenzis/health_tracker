"""Daily resting heart rate and heart rate in sleep, computed from the minute-by-minute heart rate."""
from datetime import datetime, timedelta, timezone

import pytest

from app.healthdata import resting

from .factories import make_run

DAY = datetime(2026, 11, 20)             # local day (Europe/Rome, UTC+1 in November)


def utc(h, m=0, day=DAY):
    """Local time of DAY -> ISO with offset."""
    return datetime(day.year, day.month, day.day, h, m, tzinfo=timezone(timedelta(hours=1))).isoformat()


def hr_points(start_h, minutes, bpm):
    t0 = datetime(DAY.year, DAY.month, DAY.day, start_h, tzinfo=timezone(timedelta(hours=1)))
    return [{"metric": "heart_rate", "t": (t0 + timedelta(minutes=i)).isoformat(),
             "value": bpm(i) if callable(bpm) else bpm} for i in range(minutes)]


def series(client, metric):
    return client.get(f"/api/metrics/{metric}", params={"start": "2026-11-19", "end": "2026-11-21"}).json()["points"]


def test_lowest_window_needs_close_samples():
    t = datetime(2026, 11, 20, 10)
    s = [(t + timedelta(minutes=i), v) for i, v in enumerate([70, 60, 50, 50, 50, 50, 50, 80])]
    assert resting.lowest_window(s) == pytest.approx(50)
    sparse = [(t + timedelta(minutes=5 * i), 50) for i in range(10)]      # 5 samples span 20 minutes
    assert resting.lowest_window(sparse) is None


def test_resting_and_sleep_hr_from_sync(client):
    # night 00:00-07:00 at 48 bpm, awake 07:00-23:00 at 65 with a calm stretch at 55 (10:00-10:10)
    night = hr_points(0, 7 * 60, 48)
    day = hr_points(7, 16 * 60, lambda i: 55 if 180 <= i < 190 else 65)
    client.post("/api/ingest/sleep", json={"sessions": [{"external_id": "n1", "start_time": utc(0), "end_time": utc(7)}]})
    r = client.post("/api/ingest/metrics", json={"points": night + day}).json()
    assert r["stored"] == len(night) + len(day)
    assert series(client, "resting_hr")[0] == {**series(client, "resting_hr")[0], "t": "2026-11-20", "v": 55}
    assert series(client, "sleeping_hr")[0]["v"] == 48        # the sleep is excluded from the resting value

    # an activity during the calm stretch: that window no longer counts
    run = make_run(external_id="r1", start=datetime(2026, 11, 20, 8, 55, tzinfo=timezone.utc), km=2, with_route=False)
    client.post("/api/ingest/runs", json={"runs": [run]})
    assert series(client, "resting_hr")[0]["v"] == 65
    assert client.get("/api/config").json()["hr_rest"] is None  # fewer than 3 days


def test_values_from_the_watch_or_export_win(client):
    client.post("/api/ingest/metrics", json={"source": "samsung_export", "points": [
        {"metric": "sleeping_hr", "t": "2026-11-19T23:00:00Z", "value": 51}]})       # local midnight of 20/11
    client.post("/api/ingest/sleep", json={"sessions": [{"external_id": "n1", "start_time": utc(0), "end_time": utc(7)}]})
    client.post("/api/ingest/metrics", json={"points": hr_points(0, 7 * 60, 48)})
    assert series(client, "sleeping_hr")[0]["v"] == 51
    assert series(client, "resting_hr") == []                  # no awake samples
