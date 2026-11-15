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


def add_running_details(path):
    """Aggiunge all'export la cadenza nei campioni, la tecnica di corsa (Myotest) e le soglie di FC."""
    t0 = 1741588200000
    jdir = "samsunghealth_test_20251107/jsons/com.samsung.shealth.exercise/a/"
    live = [{"start_time": t0 + i * 10000, "heart_rate": 150, "speed": 2.78, "cadence": 160 + i % 5} for i in range(180)]
    chart = [{"duration": i * 10000, "value": 30000.0 + i, "score": 1} for i in range(10)] + \
            [{"duration": 100000, "value": 0.0, "score": 3}]                       # campione senza misura
    additional = {"data": [{"service_name": "Myotest", "sampling_rate": 10000, "advanced_metrics": [
        {"data_type": "stiffness", "overall_score": 1, "score_ratio": [10.0, 80.0, 10.0], "chart_data": chart},
        {"data_type": "sconosciuta", "overall_score": 1, "chart_data": chart}]}]}
    sensing = {"heart_rate": {"is_valid": True, "at": 132, "ant": 178, "rhr": 53}}
    src = zipfile.ZipFile(path)
    files = {n: src.read(n) for n in src.namelist()}
    src.close()
    files[f"{jdir}{UUID_RUN}.com.samsung.health.exercise.live_data.json"] = json.dumps(live)
    files[f"{jdir}{UUID_RUN}.live_data_internal.json"] = json.dumps([{"elapsed_time": 1, "start_time": t0}])
    files[f"{jdir}{UUID_RUN}.additional_internal.json"] = json.dumps(additional)
    files[f"{jdir}{UUID_RUN}.sensing_status.json"] = json.dumps(sensing)
    with zipfile.ZipFile(path, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return path


def test_running_details_from_export(client, tmp_path):
    zp = add_running_details(build_zip(tmp_path / "export.zip"))
    r = read_runs(zp)[0]
    assert len(r.cadence) == 180 and len(r.hr) == 180          # live_data_internal non sostituisce live_data
    assert set(r.dynamics) == {"stiffness"} and len(r.dynamics["stiffness"].samples) == 10
    assert r.extra_metrics == {"aerobic_threshold_bpm": 132, "anaerobic_threshold_bpm": 178, "resting_hr_bpm": 53}
    with zp.open("rb") as f:
        client.post("/api/import/samsung-export", files={"file": ("export.zip", f)})
    run_id = client.get("/api/runs").json()["runs"][0]["id"]
    d = client.get(f"/api/runs/{run_id}").json()
    assert d["cadence"] and 160 <= d["cadence"][0][1] <= 165
    st = d["dynamics"]["stiffness"]
    assert st["overall_score"] == 1 and abs(st["mean"] - 30004.5) < 0.01 and len(st["samples"]) == 10
    assert d["extra_metrics"]["anaerobic_threshold_bpm"] == 178
    # riassunto senza serie (tool dell'assistente): media sì, campioni no
    from sqlmodel import Session
    from app.activities import run_detail
    from app.db import get_engine
    with Session(get_engine()) as s:
        brief = run_detail(s, run_id, streams=False)
    assert "samples" not in brief["dynamics"]["stiffness"] and brief["dynamics"]["stiffness"]["mean"]


def test_extra_from_another_source_only_fills_gaps(client):
    from tests.factories import make_run
    run = {**make_run("shd:x"), "extra_metrics": {"max_cadence": 170, "min_hr": 90, "chiave_ignota": 1}}
    client.post("/api/ingest/runs", json={"runs": [run]})
    other = {**make_run("samsung:x", source="samsung_export"), "extra_metrics": {"max_cadence": 175, "vo2_max": 48}}
    client.post("/api/ingest/runs", json={"runs": [other]})
    rid = client.get("/api/runs").json()["runs"][0]["id"]
    assert client.get(f"/api/runs/{rid}").json()["extra_metrics"] == {"max_cadence": 170, "min_hr": 90, "vo2_max": 48}
