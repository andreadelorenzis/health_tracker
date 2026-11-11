import json
import zipfile

from app.importers.samsung_export import read_runs

P = "com.samsung.health.exercise."
UUID_RUN, UUID_WALK = "aaaa-1111", "bbbb-2222"


def build_zip(path):
    header = ",".join(P + c for c in [
        "start_time", "end_time", "exercise_type", "distance", "duration", "calorie",
        "mean_heart_rate", "max_heart_rate", "altitude_gain", "count", "datauuid", "source_type"]) + ","
    rows = [
        f"2025-03-10 06:30:00.000,2025-03-10 07:00:00.000,1002,5000.0,1800000,350,150,172,40,5100,{UUID_RUN},1,",
        f"2025-03-11 18:00:00.000,2025-03-11 18:30:00.000,1001,2500.0,1800000,120,100,110,5,3000,{UUID_WALK},4,",
    ]
    csv_text = "com.samsung.shealth.exercise,6315004,3\n" + header + "\n" + "\n".join(rows) + "\n"
    base = "samsunghealth_test_20251107/"
    t0 = 1741588200000  # 2025-03-10 06:30 UTC in ms
    live = [{"start_time": t0 + i * 10000, "heart_rate": 145 + i % 10, "speed": 2.78} for i in range(180)]
    loc = [{"start_time": t0 + i * 10000, "latitude": 45.0 + i * 0.00025, "longitude": 9.0,
            "altitude": 100.0} for i in range(180)]
    jdir = f"{base}jsons/com.samsung.shealth.exercise/a/"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(base + "com.samsung.shealth.exercise.20251107120000.csv", csv_text)
        z.writestr(f"{jdir}{UUID_RUN}.com.samsung.health.exercise.live_data.json", json.dumps(live))
        z.writestr(f"{jdir}{UUID_RUN}.com.samsung.health.exercise.location_data.json", json.dumps(loc))
    return path


def test_parse_export(tmp_path):
    runs = read_runs(build_zip(tmp_path / "export.zip"))
    assert [(r.exercise_type, r.auto_detected) for r in runs] == [("running", False), ("walking", True)]
    r = runs[0]
    assert r.external_id == f"samsung:{UUID_RUN}"
    assert r.distance_m == 5000 and r.duration_s == 1800 and r.steps == 5100
    assert len(r.hr) == 180 and len(r.speed) == 180 and len(r.route) == 180
    assert r.start_time.isoformat().startswith("2025-03-10T06:30:00")


def test_import_endpoint(client, tmp_path):
    zp = build_zip(tmp_path / "export.zip")
    with zp.open("rb") as f:
        res = client.post("/api/import/samsung-export", files={"file": ("export.zip", f)}).json()
    assert res["found"] == 2 and res["created"] == 2
    with zp.open("rb") as f:
        assert client.post("/api/import/samsung-export", files={"file": ("export.zip", f)}).json()["updated"] == 2
    runs = client.get("/api/runs").json()["runs"]
    assert len(runs) == 1                          # la pagina Corse vede solo la corsa
    assert runs[0]["has_route"] and runs[0]["avg_hr"] > 140
    assert client.get("/api/stats/summary").json()["all_time"]["runs"] == 1

    acts = client.get("/api/activities").json()["activities"]
    assert [a["exercise_type"] for a in acts] == ["walking", "running"]
    assert acts[0]["auto_detected"] is True
    assert client.get("/api/activities?type=walking").json()["activities"][0]["id"] == acts[0]["id"]
    assert client.get("/api/activities?start=2025-03-11&end=2025-03-11").json()["activities"][0]["exercise_type"] == "walking"
    types = client.get("/api/activities/types").json()["types"]
    assert {t["type"] for t in types} == {"running", "walking"}
    # la camminata non deve produrre best effort / record
    walk = client.get(f"/api/runs/{acts[0]['id']}").json()
    assert walk["best_efforts"] == []


def test_reimport_splits_old_bad_merges(client, tmp_path):
    """Un DB in cui la vecchia dedup aveva fuso due sessioni dell'export viene sistemato dal re-import."""
    from sqlmodel import Session, select
    from app.db import get_engine
    from app.models import Run, RunSource
    zp = build_zip(tmp_path / "export.zip")
    with zp.open("rb") as f:
        client.post("/api/import/samsung-export", files={"file": ("export.zip", f)})
    with Session(get_engine()) as s:            # simula la fusione sbagliata: camminata attaccata alla corsa
        walk_src = s.exec(select(RunSource).where(RunSource.external_id == f"samsung:{UUID_WALK}")).one()
        run_src = s.exec(select(RunSource).where(RunSource.external_id == f"samsung:{UUID_RUN}")).one()
        s.delete(s.get(Run, walk_src.run_id))
        s.commit()
        s.add(RunSource(run_id=run_src.run_id, source="samsung_export", external_id=f"samsung:{UUID_WALK}"))
        s.commit()
    assert len(client.get("/api/activities").json()["activities"]) == 1
    with zp.open("rb") as f:
        res = client.post("/api/import/samsung-export", files={"file": ("export.zip", f)}).json()
    assert res["split"] == 1 and res["created"] == 2
    acts = client.get("/api/activities").json()["activities"]
    assert sorted(a["exercise_type"] for a in acts) == ["running", "walking"]
    assert next(a for a in acts if a["exercise_type"] == "running")["has_route"]
