import sqlite3

from app import config, db


def test_old_db_gets_new_columns(tmp_path, monkeypatch):
    """Un health.db creato prima delle attività riceve la colonna auto_detected senza perdere dati."""
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE run (id INTEGER PRIMARY KEY, start_time DATETIME NOT NULL, end_time DATETIME NOT NULL,
                   exercise_type VARCHAR NOT NULL, title VARCHAR, distance_m FLOAT, duration_s FLOAT, calories FLOAT,
                   elevation_gain_m FLOAT, steps INTEGER, avg_hr FLOAT, max_hr FLOAT, avg_cadence FLOAT,
                   has_route BOOLEAN NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)""")
    con.execute("""INSERT INTO run (start_time, end_time, exercise_type, has_route, created_at, updated_at)
                   VALUES ('2026-01-01 08:00:00', '2026-01-01 08:30:00', 'running', 0, '2026-01-01', '2026-01-01')""")
    con.commit()
    con.close()

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.reset_engine(f"sqlite:///{path}")
    try:
        from sqlmodel import Session, select
        from app.models import Run
        with Session(db.get_engine()) as s:
            run = s.exec(select(Run)).one()
            assert run.auto_detected is False
    finally:
        db.reset_engine()


def test_walk_ingested_from_app_is_activity_not_run(client):
    walk = {"external_id": "hc:walk1", "start_time": "2026-11-05T17:00:00Z", "end_time": "2026-11-05T17:40:00Z",
            "exercise_type": "walking", "auto_detected": True, "distance_m": 3200, "calories": 150}
    run = {"external_id": "hc:run1", "start_time": "2026-11-06T06:00:00Z", "end_time": "2026-11-06T06:30:00Z",
           "exercise_type": "running", "distance_m": 6000}
    assert client.post("/api/ingest/runs", json={"runs": [walk, run]}).json()["created"] == 2
    assert [r["exercise_type"] for r in client.get("/api/runs").json()["runs"]] == ["running"]
    acts = client.get("/api/activities").json()["activities"]
    assert [(a["exercise_type"], a["auto_detected"]) for a in acts] == [("running", False), ("walking", True)]
    # i record personali ignorano la camminata, anche se è l'unica con una certa distanza
    assert client.get("/api/stats/records").json()["longest_run"]["distance_m"] == 6000


def test_aborted_session_is_not_merged_with_the_real_one(client):
    """Corsa annullata dopo 5 s e corsa vera avviata 30 s dopo: sono due sessioni distinte."""
    aborted = {"external_id": "samsung:a", "source": "samsung_export", "start_time": "2026-09-20T16:36:55Z",
               "end_time": "2026-09-20T16:37:00Z", "distance_m": 5}
    real = {"external_id": "samsung:b", "source": "samsung_export", "start_time": "2026-09-20T16:37:23Z",
            "end_time": "2026-09-20T17:11:00Z", "distance_m": 3788}
    assert client.post("/api/ingest/runs", json={"runs": [aborted, real]}).json()["created"] == 2
    assert client.get("/api/stats/records").json()["longest_run"]["distance_m"] == 3788
