"""Carico e prontezza, obiettivi nutrizionali, backup del database."""
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from app import backup, config, insights
from app.db import get_engine
from app.healthdata import service as health

from .factories import make_run
from .test_food import fake_item


def z(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_training_load_ratio_and_alert(client):
    now = datetime.now(timezone.utc).replace(hour=7, minute=0, second=0, microsecond=0)
    runs = []
    # quattro settimane leggere (una corsa a settimana), poi una settimana molto pesante
    for w in range(1, 5):
        runs.append(make_run(f"easy{w}", start=now - timedelta(days=7 * w + 3), km=5, with_route=False, with_hr=False))
    for d in range(6):
        runs.append(make_run(f"hard{d}", start=now - timedelta(days=d), km=12, with_route=False, with_hr=False))
    client.post("/api/ingest/runs", json={"runs": runs})
    out = client.get("/api/load?days=14").json()
    today = out["today"]
    assert today["acute"] > today["chronic"] > 0
    assert today["ratio"] > 1.5 and today["zone"] == "rischio"
    assert any("sovraccarico" in a for a in out["alerts"])
    assert len(out["series"]) == 14


def test_readiness_from_hrv_resting_hr_and_sleep(client):
    today = datetime.now(config.LOCAL_TZ).date()
    rows = []
    for i in range(1, 31):
        day = datetime.combine(today - timedelta(days=i), datetime.min.time())
        rows += [{"metric": "sleeping_hrv", "ts": day, "value": 80 + (i % 5), "source": "t"},
                 {"metric": "sleeping_hr", "ts": day, "value": 50 + (i % 3), "source": "t"}]
    good = datetime.combine(today, datetime.min.time())
    rows += [{"metric": "sleeping_hrv", "ts": good, "value": 95, "source": "t"},
             {"metric": "sleeping_hr", "ts": good, "value": 48, "source": "t"}]
    with Session(get_engine()) as s:
        health.upsert_metrics(s, rows)
        s.commit()
    out = client.get("/api/load?days=14").json()
    t = out["today"]
    assert t["readiness"] >= 75 and t["hrv"] == 95 and t["resting_hr"] == 48 and t["hrv_z"] > 1

    with Session(get_engine()) as s:                                  # notte pessima: HRV giù, FC su
        health.upsert_metrics(s, [{"metric": "sleeping_hrv", "ts": good, "value": 60, "source": "t"},
                                  {"metric": "sleeping_hr", "ts": good, "value": 58, "source": "t"}])
        s.commit()
    assert client.get("/api/load?days=14").json()["today"]["readiness"] < 45


def test_unset_macros_fill_the_calories_left():
    from app.insights import fill_targets
    t = fill_targets({"calories": 2150, "protein": 118, "carbs": None, "fat": None, "fiber": None})
    assert (t["carbs"], t["fat"]) == (261, 70)
    assert abs(t["protein"] * 4 + t["carbs"] * 4 + t["fat"] * 9 - 2150) < 10          # la somma torna alle calorie
    t = fill_targets({"calories": 2150, "protein": 118, "carbs": None, "fat": 80, "fiber": 30})
    assert t["carbs"] == 240 and t["fiber"] == 30                                      # (2150 − 472 − 720) / 4
    assert fill_targets({k: None for k in ("calories", "protein", "carbs", "fat", "fiber")}) ==         {"calories": 2000, "protein": 50, "carbs": 260, "fat": 70, "fiber": 25}


def test_nutrition_goals_and_gym_day_alert(client):
    first = client.get("/api/food/goals").json()                # mai impostati: dieta sana, valori predefiniti
    assert first["goals"]["goal"] == "healthy" and all(first["defaults"].values())
    assert first["targets"] == {"calories": 2000, "protein": 50, "carbs": 260, "fat": 70, "fiber": 25}
    client.post("/api/gym/measurements", json={"kind": "weight", "value": 75})
    out = client.put("/api/food/goals", json={"goal": "maintain", "calories": 2500, "protein_g_per_kg": 2}).json()
    assert out["weight_kg"] == 75 and out["targets"]["protein"] == 150 and out["targets"]["calories"] == 2500
    # le 1900 kcal dopo le proteine vanno a carboidrati e grassi nella proporzione della dieta sana
    assert (out["targets"]["carbs"], out["targets"]["fat"]) == (296, 80)
    assert out["defaults"] == {"calories": False, "protein": False, "carbs": True, "fat": True, "fiber": True}

    client.post("/api/meals", json={"items": [fake_item()]})                       # ~105 kcal, 1 g di proteine
    sid = str(uuid.uuid4())
    # oggi in ora locale anche subito dopo mezzanotte: inizia al più tardi alla mezzanotte locale
    now = datetime.now(timezone.utc)
    midnight = datetime.now(config.LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    start = max(now - timedelta(hours=1), midnight)
    client.put(f"/api/gym/sessions/{sid}", json={"name": "Gambe", "started_at": z(start), "ended_at": z(min(start + timedelta(minutes=40), now)),
                                                 "status": "completed", "exercises": []})
    out = client.get("/api/food/goals").json()
    today = out["days"][-1]
    assert today["gym"] and today["low_protein_on_gym_day"] and today["percent"]["calories"] == 4
    assert out["alerts"] and "palestra" in out["alerts"][0]
    assert client.put("/api/food/goals", json={"calories": 100}).status_code == 422
    assert client.put("/api/food/goals", json={}, headers={"Authorization": ""}).status_code == 401


def test_backup_rotation_and_restore(client, tmp_path, monkeypatch):
    # HDD non preparato (manca il file HEALTH_BACKUPS): si ripiega su data/backups e lo si segnala
    monkeypatch.setattr(config, "BACKUP_DIR", str(tmp_path / "hdd-non-montato"))
    listing = client.get("/api/backups").json()
    assert listing["warning"] and listing["dir"].endswith("backups") and "hdd" not in listing["dir"]
    (tmp_path / "bk").mkdir()
    (tmp_path / "bk" / "HEALTH_BACKUPS").write_text("")
    monkeypatch.setattr(config, "BACKUP_DIR", str(tmp_path / "bk"))
    assert client.get("/api/backups").json()["warning"] is None
    client.post("/api/ingest/runs", json={"runs": [make_run("r1")]})
    b = client.post("/api/backups").json()
    assert b["name"].endswith("-manuale.db") and b["size"] > 0
    c = sqlite3.connect(tmp_path / "bk" / b["name"])
    assert c.execute("select count(*) from run").fetchone()[0] == 1
    c.close()

    client.post("/api/ingest/runs", json={"runs": [make_run("r2", start=datetime(2026, 11, 4, 7, tzinfo=timezone.utc))]})
    assert len(client.get("/api/activities").json()["activities"]) == 2
    out = client.post(f"/api/backups/{b['name']}/restore").json()
    assert out["safety_backup"].endswith("-prima-del-ripristino.db")
    names = [x["name"] for x in client.get("/api/backups").json()["backups"]]
    assert out["safety_backup"] in names and b["name"] in names              # stesso giorno: restano entrambi
    # ripristinare il "prima del ripristino" stesso: funziona e ne resta uno solo, con lo stato appena sostituito
    out2 = client.post(f"/api/backups/{out['safety_backup']}/restore").json()
    assert len(client.get("/api/activities").json()["activities"]) == 2
    names = [x["name"] for x in client.get("/api/backups").json()["backups"]]
    assert [n for n in names if n.endswith("-prima-del-ripristino.db")] == [out2["safety_backup"]]
    safety = next(x for x in client.get("/api/backups").json()["backups"] if x["name"] == out2["safety_backup"])
    assert safety["restore"]["restored_from"] == out["safety_backup"] and safety["restore"]["restored_at"]
    assert not list((tmp_path / "bk").glob(f"{out['safety_backup']}.json"))      # tolto insieme al suo backup
    client.post(f"/api/backups/{b['name']}/restore")
    assert len(client.get("/api/activities").json()["activities"]) == 1          # tornato come al backup
    assert client.post("/api/backups/passwd/restore").status_code == 404
    assert client.post("/api/backups/health-20990101-000000.db/restore").status_code == 404
    assert client.get("/api/backups", headers={"Authorization": ""}).status_code == 401

    # rotazione: 7 giornalieri + 4 settimanali
    folder = tmp_path / "bk"
    for p in folder.glob("*.db"):
        p.unlink()
    day0 = datetime(2026, 11, 13)
    for i in range(60):
        (folder / f"health-{(day0 - timedelta(days=i)):%Y%m%d}-030000.db").write_bytes(b"x")
    backup.rotate()
    kept = sorted(p.name for p in folder.glob("*.db"))
    assert len(kept) == 11 and kept[-1] == "health-20261113-030000.db"
    # "prima del ripristino": se ne tiene solo l'ultimo, e un automatico dello stesso giorno non lo cancella
    for i in range(3):
        (folder / f"health-20261113-04{i:02d}00-prima-del-ripristino.db").write_bytes(b"x")
    backup.rotate()
    assert [p.name for p in folder.glob("*-prima-del-ripristino.db")] == ["health-20261113-040200-prima-del-ripristino.db"]
    assert (folder / "health-20261113-030000.db").exists()


def test_maybe_backup_once_a_day_from_midnight(client, tmp_path, monkeypatch):
    (tmp_path / "bk2").mkdir()
    (tmp_path / "bk2" / "HEALTH_BACKUPS").write_text("")
    monkeypatch.setattr(config, "BACKUP_DIR", str(tmp_path / "bk2"))
    now = datetime.now(config.LOCAL_TZ)
    backup.make_backup(backup.SAFETY, rotate_after=False)                           # questo non conta
    made = backup.maybe_backup(now.replace(hour=0, minute=0))
    assert made is not None and backup.NAME.match(made["name"]).group(3) is None
    assert backup.maybe_backup(now) is None                                         # già fatto oggi
    assert not backup.has_daily_backup((now - timedelta(days=1)).strftime("%Y%m%d"))

    # un manuale dopo l'automatico: la rotazione tiene il manuale e il giorno resta coperto (niente doppioni)
    manual = backup.make_backup("manuale")
    assert backup.maybe_backup(now) is None
    assert [b["name"] for b in backup.list_backups() if backup.NAME.match(b["name"]).group(3) != backup.SAFETY] == [manual["name"]]


def test_assistant_tools(client):
    from app.agent.tools import TOOLS
    assert TOOLS["training_load"].kind == "read" and TOOLS["set_nutrition_goals"].kind == "write"
    with Session(get_engine()) as s:
        t = TOOLS["nutrition_goals"]
        assert "targets" in t.fn(s, t.validate({}))
        t = TOOLS["training_load"]
        assert len(t.fn(s, t.validate({"days": 14}))["series"]) == 14
    assert insights.TYPE_RPE["walking"] < insights.TYPE_RPE["running"]


def test_failed_backup_leaves_no_file(client, tmp_path, monkeypatch):
    (tmp_path / "bk3").mkdir()
    (tmp_path / "bk3" / "HEALTH_BACKUPS").write_text("")
    monkeypatch.setattr(config, "BACKUP_DIR", str(tmp_path / "bk3"))
    monkeypatch.setattr(backup, "_db_path", lambda: tmp_path / "manca" / "health.db")
    try:
        backup.make_backup("manuale")
    except Exception:
        pass
    assert not list((tmp_path / "bk3").glob("*.db"))
    assert not backup.has_daily_backup(datetime.now(config.LOCAL_TZ).strftime("%Y%m%d"))
