"""Ripetute e recuperi: riconoscimento dalla velocità e intervalli esatti dall'export di Samsung Health."""
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from app.intervals import END_LAG_S, START_LAG_S, detect
from tests.test_samsung_export import UUID_RUN, build_zip

START = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)


def watch_speed(plan, lag=13):
    """Velocità al secondo per un piano [(secondi, m/s)], in ritardo di `lag` s come quella dell'orologio."""
    true = [v for secs, v in plan for _ in range(secs)]
    return [(float(t), true[max(0, t - lag)]) for t in range(len(true))]


def reps_plan(n=5, work=290, rest=152, fast=3.45, slow=1.5):
    plan = []
    for k in range(n):
        plan += [(work, fast), (rest, slow)]
    return plan


def test_detects_reps_and_corrects_watch_lag():
    segs = detect(watch_speed(reps_plan(), lag=round((START_LAG_S + END_LAG_S) / 2)))
    work = [(a, b) for a, b, k in segs if k == "work"]
    assert len(work) == 5 and [k for _, _, k in segs].count("recovery") == 5
    for i, (a, b) in enumerate(work):
        assert a == pytest.approx(i * 442, abs=6) and b - a == pytest.approx(290, abs=8)


def test_continuous_runs_are_not_intervals():
    assert detect(watch_speed([(2400, 2.2)])) == []                                   # lento e costante
    assert detect(watch_speed([(900, 2.3), (40, 0.0), (1200, 2.3), (60, 0.0), (900, 2.3)])) == []  # due semafori
    # lungo con camminate a caso: tratti di corsa troppo diversi tra loro
    assert detect(watch_speed([(420, 2.2), (55, 1.4), (1800, 2.2), (48, 1.4), (420, 2.2), (100, 1.4),
                               (900, 2.2), (95, 1.4), (800, 2.2)])) == []


def test_pyramid_with_equal_recoveries():
    plan = []
    for work in (60, 120, 180, 120, 60):
        plan += [(work, 3.8), (90, 1.4)]
    assert [k for _, _, k in detect(watch_speed(plan))].count("work") == 5


def test_auto_intervals_in_run_detail(client):
    speed = watch_speed([(300, 1.4)] + reps_plan(n=4))                                # parte camminando
    total = len(speed)
    run = {"external_id": "shd:1", "source": "samsung_health", "start_time": START.isoformat(),
           "end_time": (START + timedelta(seconds=total)).isoformat(), "exercise_type": "running",
           "speed": [{"t": (START + timedelta(seconds=t)).isoformat(), "mps": v} for t, v in speed],
           "hr": [{"t": (START + timedelta(seconds=t)).isoformat(), "bpm": 170 if v > 3 else 140} for t, v in speed]}
    client.post("/api/ingest/runs", json={"runs": [run]})
    run_id = client.get("/api/runs").json()["runs"][0]["id"]
    iv = client.get(f"/api/runs/{run_id}").json()["intervals"]
    assert iv["source"] == "auto"
    kinds = [r["kind"] for r in iv["items"]]
    assert kinds[0] == "warmup" and kinds.count("work") == 4
    reps = [r for r in iv["items"] if r["kind"] == "work"]
    assert [r["rep"] for r in reps] == [1, 2, 3, 4]
    assert all(r["distance_m"] == pytest.approx(1000, rel=0.05) and r["avg_hr"] > 160 for r in reps)


def add_intervals(path, t0=1741588200000):
    """Export con un allenamento a intervalli: 3 ripetute da 1 km, recuperi da 2:30, un extra di 10 s."""
    jdir = "samsunghealth_test_20251107/jsons/com.samsung.shealth.exercise/a/"
    plan = [(1, 290, 3.45), (2, 150, 1.6), (3, 300, 3.33), (4, 150, 1.6), (5, 310, 3.23), (6, 10, 1.4)]
    live, internal, t = [], [], 0
    for k, secs, v in plan:
        for _ in range(secs):
            live.append({"start_time": t0 + t * 1000, "speed": v, "distance": v, "heart_rate": 150})
            internal.append({"start_time": t0 + t * 1000, "interval": k, "segment": 1, "elapsed_time": t * 1000})
            t += 1
    additional = {"data": [{"service_name": "Interval Training", "version": 1, "intervals": [
        {"interval": 1, "interval_type": 1}, {"interval": 2, "interval_type": 2}, {"interval": 3, "interval_type": 1},
        {"interval": 4, "interval_type": 2}, {"interval": 5, "interval_type": 1}, {"interval": 6, "interval_type": 3}]}]}
    src = zipfile.ZipFile(path)
    files = {n: src.read(n) for n in src.namelist()}
    src.close()
    files[f"{jdir}{UUID_RUN}.com.samsung.health.exercise.live_data.json"] = json.dumps(live)
    files[f"{jdir}{UUID_RUN}.live_data_internal.json"] = json.dumps(internal)
    files[f"{jdir}{UUID_RUN}.additional_internal.json"] = json.dumps(additional)
    with zipfile.ZipFile(path, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return path


def test_exact_intervals_from_export_win(client, tmp_path):
    zp = add_intervals(build_zip(tmp_path / "export.zip"))
    with zp.open("rb") as f:
        client.post("/api/import/samsung-export", files={"file": ("export.zip", f)})
    run = client.get("/api/runs").json()["runs"][0]
    iv = client.get(f"/api/runs/{run['id']}").json()["intervals"]
    assert iv["source"] == "samsung"
    assert [r["kind"] for r in iv["items"]] == ["work", "recovery", "work", "recovery", "work", "extra"]
    assert [r["duration_s"] for r in iv["items"]] == [290, 150, 300, 150, 310, 9]
    assert [r["distance_m"] for r in iv["items"][:3]] == [1000.5, 240, 999]
    assert iv["items"][0]["pace_s_per_km"] == pytest.approx(289.9, abs=0.1)

    # la sincronizzazione dal telefono (stessa corsa, senza intervalli) non cancella quelli esatti
    other = {"external_id": "shd:x", "source": "samsung_health", "start_time": run["start_time"],
             "end_time": run["end_time"], "exercise_type": "running", "distance_m": 5000}
    assert client.post("/api/ingest/runs", json={"runs": [other]}).json()["merged"] == 1
    assert client.get(f"/api/runs/{run['id']}").json()["intervals"]["source"] == "samsung"
