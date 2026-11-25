from datetime import datetime, timedelta, timezone
from app import config

from tests.factories import make_run


def test_requires_token(client):
    r = client.post("/api/ingest/runs", json={"runs": []}, headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


def test_ingest_is_idempotent(client):
    payload = {"runs": [make_run()]}
    assert client.post("/api/ingest/runs", json=payload).json() == {"created": 1, "updated": 0, "merged": 0}
    assert client.post("/api/ingest/runs", json=payload).json() == {"created": 0, "updated": 1, "merged": 0}
    runs = client.get("/api/runs").json()
    assert runs["total"] == 1
    r = runs["runs"][0]
    assert r["distance_m"] == 5000
    assert abs(r["pace_s_per_km"] - 300) < 1
    assert r["has_route"] and 140 <= r["avg_hr"] <= 160
    assert abs(r["avg_cadence"] - 170) < 1


def test_merge_across_sources(client):
    hc = make_run("hc-1", with_route=False)
    start = datetime(2026, 11, 2, 7, 0, 30, tzinfo=timezone.utc)  # 30 s di scarto
    sam = make_run("samsung:abc", start=start, source="samsung_export", with_hr=False)
    client.post("/api/ingest/runs", json={"runs": [hc]})
    res = client.post("/api/ingest/runs", json={"runs": [sam]}).json()
    assert res["merged"] == 1
    runs = client.get("/api/runs").json()["runs"]
    assert len(runs) == 1
    detail = client.get(f"/api/runs/{runs[0]['id']}").json()
    assert detail["sources"] == ["health_connect", "samsung_export"]
    assert detail["hr"] and detail["route"]          # FC da HC, GPS da Samsung
    # re-import dello stesso export: niente duplicati
    assert client.post("/api/ingest/runs", json={"runs": [sam]}).json()["updated"] == 1
    assert client.get("/api/runs").json()["total"] == 1


def test_detail_splits_and_best_efforts(client):
    client.post("/api/ingest/runs", json={"runs": [make_run(km=10.5, pace_s=300)]})
    rid = client.get("/api/runs").json()["runs"][0]["id"]
    d = client.get(f"/api/runs/{rid}").json()
    assert len(d["splits"]) == 11
    assert all(abs(s["pace_s_per_km"] - 300) < 3 for s in d["splits"])
    be = {e["distance_m"]: e["time_s"] for e in d["best_efforts"]}
    assert abs(be[1000] - 300) < 10 and abs(be[5000] - 1500) < 15 and abs(be[10000] - 3000) < 20
    assert d["speed"] and d["elevation"]


def this_week(now, back):
    """`now - back`, ma dentro la settimana, il mese e l'anno locali correnti (i test girano anche il lunedì all'una)."""
    day = now.astimezone(config.LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    starts = [day - timedelta(days=day.weekday()), day.replace(day=1), day.replace(month=1, day=1)]
    return max(now - back, *(d.astimezone(timezone.utc) for d in starts))


def test_stats_and_records(client):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    client.post("/api/ingest/runs", json={"runs": [
        make_run("a", start=this_week(now, timedelta(hours=3)), km=5, pace_s=330),
        make_run("b", start=now - timedelta(days=40), km=10, pace_s=290),
    ]})
    s = client.get("/api/stats/summary?period=week&count=10").json()
    assert len(s["buckets"]) == 10
    assert s["current"]["week"]["runs"] == 1
    assert s["all_time"]["runs"] == 2 and s["all_time"]["distance_m"] == 15000
    rec = client.get("/api/stats/records").json()
    five = next(e for e in rec["best_efforts"] if e["distance_m"] == 5000)
    assert abs(five["time_s"] - 1450) < 15        # la 10k più veloce contiene la 5k migliore
    assert rec["longest_run"]["distance_m"] == 10000
    assert len(client.get("/api/stats/trend").json()) == 2


def test_estimated_best_effort_without_streams(client):
    client.post("/api/ingest/runs", json={"runs": [make_run(with_route=False, with_hr=False)]})
    rec = client.get("/api/stats/records").json()["best_efforts"]
    assert rec and all(e["estimated"] for e in rec)


def test_dashboard_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "<html" in r.text.lower()


def test_current_month_and_year_totals(client):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    client.post("/api/ingest/runs", json={"runs": [make_run("x", start=this_week(now, timedelta(hours=2)), km=8)]})
    cur = client.get("/api/stats/summary?period=week").json()["current"]
    assert cur["week"]["runs"] == cur["month"]["runs"] == cur["year"]["runs"] == 1
    assert cur["year"]["distance_m"] == 8000


def test_cadence_from_source_wins_and_fills_later(client):
    run = make_run("shd:cad")
    run.pop("steps", None)
    client.post("/api/ingest/runs", json={"runs": [run]})
    assert client.get("/api/runs").json()["runs"][0]["avg_cadence"] is None
    # la sincronizzazione successiva porta la cadenza media della fonte (151 spm su Samsung Health)
    client.post("/api/ingest/runs", json={"runs": [{**run, "avg_cadence": 151.0, "steps": 4000}]})
    assert client.get("/api/runs").json()["runs"][0]["avg_cadence"] == 151.0


def test_best_effort_rank_across_runs(client):
    from datetime import timedelta
    base = datetime(2026, 10, 1, 7, 0, tzinfo=timezone.utc)
    for i, p in enumerate([300, 280, 320]):                     # passi: 5:00, 4:40, 5:20 al km
        client.post("/api/ingest/runs", json={"runs": [make_run(f"r{i}", start=base + timedelta(days=i), pace_s=p)]})
    runs = {r["pace_s_per_km"] // 1: r["id"] for r in client.get("/api/runs").json()["runs"]}
    rank = lambda rid: {e["distance_m"]: e["rank"] for e in client.get(f"/api/runs/{rid}").json()["best_efforts"]}
    assert rank(runs[280])[1000] == 1 and rank(runs[300])[1000] == 2 and rank(runs[320])[5000] == 3


def test_dashboard_files_are_revalidated(client):
    assert client.get("/nx/main.js").headers["cache-control"] == "no-cache"
    assert client.get("/").headers["cache-control"] == "no-cache"
