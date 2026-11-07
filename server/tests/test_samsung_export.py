import json
import zipfile

from app.importers.samsung_export import read_runs

P = "com.samsung.health.exercise."
UUID_RUN, UUID_WALK = "aaaa-1111", "bbbb-2222"


def build_zip(path):
    header = ",".join(P + c for c in [
        "start_time", "end_time", "exercise_type", "distance", "duration", "calorie",
        "mean_heart_rate", "max_heart_rate", "altitude_gain", "count", "datauuid"]) + ","
    rows = [
        f"2025-03-10 06:30:00.000,2025-03-10 07:00:00.000,1002,5000.0,1800000,350,150,172,40,5100,{UUID_RUN},",
        f"2025-03-11 18:00:00.000,2025-03-11 18:30:00.000,1001,2500.0,1800000,120,100,110,5,3000,{UUID_WALK},",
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
    assert len(runs) == 1                         # la camminata viene scartata
    r = runs[0]
    assert r.external_id == f"samsung:{UUID_RUN}"
    assert r.distance_m == 5000 and r.duration_s == 1800 and r.steps == 5100
    assert len(r.hr) == 180 and len(r.speed) == 180 and len(r.route) == 180
    assert r.start_time.isoformat().startswith("2025-03-10T06:30:00")


def test_import_endpoint(client, tmp_path):
    zp = build_zip(tmp_path / "export.zip")
    with zp.open("rb") as f:
        res = client.post("/api/import/samsung-export", files={"file": ("export.zip", f)}).json()
    assert res["found"] == 1 and res["created"] == 1
    with zp.open("rb") as f:
        assert client.post("/api/import/samsung-export", files={"file": ("export.zip", f)}).json()["updated"] == 1
    run = client.get("/api/runs").json()["runs"][0]
    assert run["has_route"] and run["avg_hr"] > 140
