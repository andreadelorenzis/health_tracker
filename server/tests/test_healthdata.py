"""Import di sonno, metriche e dati grezzi da un export sintetico; API, sincronizzazione e tool."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from app import config
from app.db import get_engine
from app.healthdata import service
from app.importers.samsung_data import import_health_data, parse_csv
from app.importers.samsung_export import ExportReader

STAMP = "20261107025693"


def ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def z(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S.000")


def write_csv(root, dataset, header, rows, version="7013001,3"):
    lines = [f"{dataset},{version}", ",".join(header)] + [",".join(str(v) for v in r) for r in rows]
    (root / f"{dataset}.{STAMP}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture()
def export(tmp_path):
    """Export finto: una notte con fasi, un pisolino, FC con serie fine, riepiloghi giornalieri, peso."""
    root = tmp_path / "samsunghealth_test"
    root.mkdir()
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    night_start = yesterday - timedelta(hours=1)            # 23:00 UTC di due giorni fa
    night_end = night_start + timedelta(hours=8)
    nap_start = yesterday + timedelta(hours=13)             # primo pomeriggio
    nap_end = nap_start + timedelta(minutes=40)

    p = "com.samsung.health.sleep."
    write_csv(root, "com.samsung.shealth.sleep",
              ["sleep_score", "efficiency", "sleep_duration", "sleep_cycle", f"{p}start_time", f"{p}end_time",
               f"{p}datauuid", f"{p}time_offset"],
              [[82, 91.0, 440, 4, fmt(night_start), fmt(night_end), "night-1", "UTC+0100"],
               [0, 80.0, 35, 0, fmt(nap_start), fmt(nap_end), "nap-1", "UTC+0100"]])
    stages = []
    t = night_start
    for i, (code, minutes) in enumerate([(40002, 120), (40003, 90), (40004, 100), (40001, 20), (40002, 150)]):
        stages.append([fmt(t), "night-1", code, "UTC+0100", fmt(t + timedelta(minutes=minutes)), f"st-{i}"])
        t += timedelta(minutes=minutes)
    write_csv(root, "com.samsung.health.sleep_stage",
              ["start_time", "sleep_id", "stage", "time_offset", "end_time", "datauuid"], stages)
    write_csv(root, "com.samsung.shealth.vitality.nap_data", ["start_time", "end_time", "datauuid"],
              [[fmt(nap_start), fmt(nap_end), "napdata-1"]])

    hr = "com.samsung.health.heart_rate."
    hr_file = "hr-1.com.samsung.health.heart_rate.binning_data.json"
    write_csv(root, "com.samsung.shealth.tracker.heart_rate",
              [f"{hr}start_time", f"{hr}heart_rate", f"{hr}binning_data", f"{hr}datauuid"],
              [[fmt(yesterday + timedelta(hours=10)), 70.0, hr_file, "hr-1"],
               [fmt(yesterday + timedelta(hours=12)), 64.0, "", "hr-2"]])
    jdir = root / "jsons" / "com.samsung.shealth.tracker.heart_rate" / "h"
    jdir.mkdir(parents=True)
    bins = [{"heart_rate": 60.0 + i, "start_time": ms(yesterday + timedelta(hours=10, minutes=i)),
             "end_time": ms(yesterday + timedelta(hours=10, minutes=i + 1))} for i in range(5)]
    bins.append({"heart_rate": 999.0, "start_time": ms(yesterday + timedelta(hours=11)), "end_time": 0})  # assurdo
    (jdir / hr_file).write_text(json.dumps(bins))

    # due righe per lo stesso giorno (due dispositivi): vale il massimo
    write_csv(root, "com.samsung.shealth.activity.day_summary",
              ["step_count", "distance", "calorie", "floor_count", "active_time", "datauuid", "day_time"],
              [[3000, 2100.5, 120.0, 2, 1_800_000, "day-a", fmt(yesterday)],
               [8000, 5600.0, 310.0, 5, 3_600_000, "day-b", fmt(yesterday)]])
    write_csv(root, "com.samsung.health.weight", ["start_time", "weight", "body_fat", "datauuid"],
              [[fmt(yesterday + timedelta(hours=7)), 74.2, 15.5, "w-1"]])
    write_csv(root, "com.samsung.shealth.badge", ["title", "datauuid"], [["Primo traguardo", "b-1"]])
    return root, yesterday


def do_import(root) -> dict:
    with Session(get_engine()) as s:
        return import_health_data(s, ExportReader(root))


def test_parse_csv_strips_metadata_and_prefixes():
    raw = b"com.samsung.shealth.sleep,7013001,12\ncom.samsung.health.sleep.start_time,score\n2026-01-01 00:00:00.000,80\n,\n"
    assert parse_csv(raw) == [{"start_time": "2026-01-01 00:00:00.000", "score": "80"}]


def test_import_is_complete_and_repeatable(client, export):
    root, day = export
    first = do_import(root)
    assert first["sleep"] == {"created": 2, "stages": 5}
    assert first["metrics"] == {"active_calories": 1, "active_time_min": 1, "body_fat": 1, "distance_day": 1,
                                "floors": 1, "heart_rate": 6, "steps": 1, "weight": 1}
    assert "com.samsung.shealth.badge" not in first["raw"]
    assert first["raw"]["com.samsung.health.sleep_stage"] == 5
    assert first["json_files"] == {"com.samsung.shealth.tracker.heart_rate": 1}

    again = do_import(root)                                  # nessun doppione
    assert again["sleep"] == {"updated": 2, "stages": 5}
    assert len(client.get("/api/sleep").json()["sleep"]) == 2
    overview = {m["metric"]: m for m in client.get("/api/metrics").json()["metrics"]}
    assert overview["heart_rate"]["count"] == 6 and overview["steps"]["last_value"] == 8000
    assert overview["weight"]["label"] == "Peso" and overview["weight"]["unit"] == "kg"
    raw = {d["dataset"]: d["count"] for d in client.get("/api/raw").json()["datasets"]}
    assert raw["com.samsung.shealth.activity.day_summary"] == 2

    rows = client.get("/api/raw/com.samsung.health.weight").json()
    assert rows["total"] == 1 and rows["rows"][0]["weight"] == "74.2"
    assert client.get("/api/raw/inesistente").status_code == 404


def test_sleep_api(client, export):
    root, day = export
    do_import(root)
    sleeps = client.get("/api/sleep").json()["sleep"]
    nap, night = sleeps[0], sleeps[1]
    assert nap["is_nap"] and not night["is_nap"]
    assert night["duration_min"] == 440 and night["score"] == 82 and night["cycles"] == 4
    assert (night["light_min"], night["deep_min"], night["rem_min"], night["awake_min"]) == (270, 90, 100, 20)
    assert len(client.get("/api/sleep?naps=false").json()["sleep"]) == 1

    detail = client.get(f"/api/sleep/{night['id']}").json()
    assert [s["stage"] for s in detail["stages"]] == ["light", "deep", "rem", "awake", "light"]
    assert detail["stages"][1] == {"stage": "deep", "start_min": 120, "end_min": 210}
    assert client.get("/api/sleep/9999").status_code == 404

    summary = client.get("/api/sleep/summary?days=7").json()
    last = summary["last_night"]
    assert last["duration_min"] == 440 and last["deep_min"] == 90 and last["naps"] == 1 and last["nap_min"] == 35
    assert summary["avg_7"]["nights"] == 1 and summary["avg_7"]["duration_min"] == 440
    assert len(summary["nights"]) == 7


def test_metric_series(client, export):
    root, day = export
    do_import(root)
    d = day.date().isoformat()
    hr = client.get(f"/api/metrics/heart_rate?start={d}&end={d}&aggregate=day").json()
    assert hr["points"] == [{"t": d, "v": 62.333, "min": 60.0, "max": 64.0, "n": 6}]   # 60..64 + 64, senza il 999
    assert hr["unit"] == "bpm" and hr["fn"] == "avg"
    raw = client.get(f"/api/metrics/heart_rate?start={d}&end={d}&aggregate=raw").json()
    assert len(raw["points"]) == 6
    steps = client.get(f"/api/metrics/steps?start={d}&end={d}").json()
    assert steps["points"][0]["v"] == 8000 and steps["daily"] and steps["fn"] == "sum"
    assert client.get("/api/metrics/steps?fn=mediana").status_code == 400
    assert client.get("/api/metrics/inesistente").json()["points"] == []


def test_sync_endpoints_merge_with_export(client, export):
    root, day = export
    do_import(root)
    night = client.get("/api/sleep?naps=false").json()["sleep"][0]
    # lo stesso sonno letto dall'app, con qualche secondo di differenza: si unisce a quello dell'export
    payload = {"sessions": [
        {"external_id": "shd:night", "start_time": night["start_time"].replace(".000", ""), "end_time": night["end_time"],
         "score": 50, "stages": [{"start": night["start_time"], "end": night["end_time"], "stage": "light"}]},
        {"external_id": "shd:new", "start_time": z(day + timedelta(days=1, hours=1)),
         "end_time": z(day + timedelta(days=1, hours=8)),
         "stages": [{"start": z(day + timedelta(days=1, hours=1)), "end": z(day + timedelta(days=1, hours=8)),
                     "stage": "deep"}]},
    ]}
    assert client.post("/api/ingest/sleep", json=payload).json() == {"created": 1, "updated": 0, "merged": 1}
    assert client.post("/api/ingest/sleep", json=payload).json() == {"created": 0, "updated": 1, "merged": 1}
    sleeps = client.get("/api/sleep?naps=false").json()["sleep"]
    assert len(sleeps) == 2
    assert sleeps[1]["score"] == 82 and sleeps[1]["deep_min"] == 90           # l'export non viene sovrascritto
    assert sleeps[0]["duration_min"] == 420 and sleeps[0]["deep_min"] == 420

    t = z(day + timedelta(days=1, hours=9))
    points = {"points": [{"metric": "heart_rate", "t": t, "value": 58}, {"metric": "blood_oxygen", "t": t, "value": 97}]}
    assert client.post("/api/ingest/metrics", json=points).json() == {"received": 2, "stored": 2}
    points["points"][0]["value"] = 59
    client.post("/api/ingest/metrics", json=points)
    overview = {m["metric"]: m for m in client.get("/api/metrics").json()["metrics"]}
    assert overview["heart_rate"]["count"] == 7 and overview["heart_rate"]["last_value"] == 59

    last = client.get("/api/ingest/last-sync-data").json()
    assert last["sleep"].startswith((day + timedelta(days=1)).date().isoformat())
    assert set(last["metrics"]) == {"heart_rate", "blood_oxygen"}
    for path in ("/api/ingest/sleep", "/api/ingest/metrics"):
        assert client.post(path, json={}, headers={"Authorization": ""}).status_code == 401
    assert client.post("/api/ingest/metrics", json={"points": [{"metric": "DROP TABLE", "t": t, "value": 1}]}).status_code == 422


def test_assistant_tools(client, export):
    root, day = export
    do_import(root)
    from app.agent.tools import TOOLS
    with Session(get_engine()) as s:
        def run(name, **args):
            t = TOOLS[name]
            return t.fn(s, t.validate(args))
        assert run("sleep_summary", days=7)["last_night"]["duration_min"] == 440
        assert run("list_sleep", include_naps=False)["count"] == 1
        assert "steps" in {m["metric"] for m in run("list_metrics")["metrics"]}
        assert run("metric_series", metric="steps", start=day.date().isoformat())["points"][0]["v"] == 8000
        assert run("list_raw_datasets")["datasets"]
    assert TOOLS["list_raw_datasets"].simple is False and TOOLS["sleep_summary"].kind == "read"


def test_daily_metric_keeps_local_day(client, monkeypatch):
    """Per le metriche giornaliere ts è il giorno locale: nessuna conversione di fuso."""
    with Session(get_engine()) as s:
        service.upsert_metrics(s, [{"metric": "steps", "ts": datetime(2026, 7, 1), "value": 5000, "source": "t"}])
        s.commit()
    out = client.get("/api/metrics/steps?start=2026-07-01&end=2026-07-01").json()
    assert out["points"] == [{"t": "2026-07-01", "v": 5000, "min": 5000, "max": 5000, "n": 1}]
    assert str(config.LOCAL_TZ) == "Europe/Rome"


def test_manual_sleep(client):
    body = {"start": "2026-01-10T23:30", "end": "2026-01-11T07:00", "awake_min": 30}
    s = client.post("/api/sleep", json=body).json()
    assert s["source"] == "manual" and s["duration_min"] == 420 and s["in_bed_min"] == 450 and not s["is_nap"]
    assert s["local_start"].startswith("2026-01-10T23:30") and s["night"] == "2026-01-11"
    assert client.post("/api/sleep", json={"start": "2026-01-11T06:00", "end": "2026-01-11T08:00"}).status_code == 400
    assert client.post("/api/sleep", json={"start": "2026-01-12T08:00", "end": "2026-01-12T07:00"}).status_code == 400
    assert client.post("/api/sleep", json={"start": "2099-01-12T01:00", "end": "2099-01-12T07:00"}).status_code == 400
    nap = client.post("/api/sleep", json={"start": "2026-01-11T14:00", "end": "2026-01-11T14:40"}).json()
    assert nap["is_nap"] and nap["duration_min"] == 40
    assert client.post("/api/sleep", json=body, headers={"Authorization": ""}).status_code == 401
    assert client.delete(f"/api/sleep/{s['id']}").json() == {"deleted": s["id"]}
    assert client.get(f"/api/sleep/{s['id']}").status_code == 404


def test_only_manual_sleep_can_be_deleted(client, export):
    root, _ = export
    do_import(root)
    sid = client.get("/api/sleep").json()["sleep"][0]["id"]
    assert client.delete(f"/api/sleep/{sid}").status_code == 400
