"""Workout tracker: esercizi, blueprint, sessioni, collegamento alle attività, misure, media."""
import io
import uuid
from datetime import datetime, timedelta, timezone

from app import config

from .factories import make_run

BLUEPRINT = {
    "name": "Spinta A", "notes": "petto e spalle",
    "blocks": [
        {"kind": "straight", "exercises": [
            {"exercise_id": "Barbell_Bench_Press_-_Medium_Grip", "rest_s": 120, "sets": [
                {"type": "warmup", "reps": 10, "weight_kg": 40},
                {"reps": 8, "weight_kg": 70}, {"reps": 8, "weight_kg": 70}]}]},
        {"kind": "superset", "rounds": 3, "exercises": [
            {"exercise_id": "Side_Lateral_Raise", "sets": [{"reps": 12, "weight_kg": 8}]},
            {"exercise_id": "Triceps_Pushdown", "sets": [{"reps": 12, "weight_kg": 25}]}]},
    ],
}


def z(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_exercise_library(client):
    r = client.get("/api/gym/exercises?q=panca").json()["exercises"]
    assert any(e["id"] == "Dumbbell_Bench_Press" and e["name"] == "Panca piana con manubri" for e in r)
    assert client.get("/api/gym/exercises?q=bench press").json()["exercises"]          # anche in inglese
    legs = client.get("/api/gym/exercises?muscle=quadricipiti&limit=300").json()["exercises"]
    assert legs and all("quadriceps" in e["primary_muscles"] for e in legs)
    d = client.get("/api/gym/exercises/Barbell_Squat").json()
    assert d["name"] == "Squat con bilanciere" and d["instructions"] and d["images"] == 2
    assert d["video_search"].startswith("https://www.youtube.com/results?search_query=")

    custom = client.post("/api/gym/exercises", json={"name": "Panca al muro", "primary_muscles": ["chest"]}).json()
    assert custom["is_custom"] and custom["id"].startswith("custom-")
    patched = client.patch(f"/api/gym/exercises/{custom['id']}", json={"video_url": "https://youtu.be/x"}).json()
    assert patched["video_url"] == "https://youtu.be/x"
    assert client.patch("/api/gym/exercises/Barbell_Squat", json={"video_url": "javascript:x"}).status_code == 400
    assert client.delete("/api/gym/exercises/Barbell_Squat").status_code == 400          # solo i personalizzati
    assert client.delete(f"/api/gym/exercises/{custom['id']}").status_code == 200


def test_template_crud_and_validation(client):
    t = client.post("/api/gym/templates", json=BLUEPRINT).json()
    assert t["exercise_count"] == 3 and t["set_count"] == 3 + 3 * 2
    assert t["blocks"][1]["exercises"][0]["name"] == "Alzate laterali"
    bad = {**BLUEPRINT, "blocks": [{"kind": "straight", "exercises": [{"exercise_id": "Inventato"}]}]}
    assert "inesistenti" in client.post("/api/gym/templates", json=bad).json()["detail"]
    assert client.post("/api/gym/templates", json={**BLUEPRINT, "blocks": [{"kind": "yoga", "exercises": []}]}).status_code == 422
    copy = client.post(f"/api/gym/templates/{t['id']}/duplicate").json()
    assert copy["name"] == "Spinta A (copia)"
    client.post(f"/api/gym/templates/{copy['id']}/archive")
    assert [x["id"] for x in client.get("/api/gym/templates").json()["templates"]] == [t["id"]]
    assert len(client.get("/api/gym/templates?archived=true").json()["templates"]) == 2


def test_session_is_a_copy_and_blocks_blueprint_edits(client):
    t = client.post("/api/gym/templates", json=BLUEPRINT).json()
    s = client.post("/api/gym/sessions", json={"template_id": t["id"]}).json()
    assert s["status"] == "in_progress" and s["name"] == "Spinta A"
    assert [len(e["sets"]) for e in s["exercises"]] == [3, 3, 3]               # superset: una serie per giro
    assert [x["round"] for x in s["exercises"][1]["sets"]] == [1, 2, 3]
    active = client.get("/api/gym/sessions/active").json()["session"]
    assert active["template_blocks"][1]["kind"] == "superset" and active["template_blocks"][1]["rounds"] == 3
    assert s["exercises"][0]["sets"][0]["set_type"] == "warmup" and s["exercises"][0]["sets"][1]["rest_s"] == 120

    # durante l'allenamento i blueprint non si toccano, e non si apre una seconda sessione
    assert client.put(f"/api/gym/templates/{t['id']}", json=BLUEPRINT).status_code == 409
    assert client.post("/api/gym/templates", json=BLUEPRINT).status_code == 409
    assert client.post("/api/gym/sessions", json={}).status_code == 409

    # modifica della sessione: serie fatta con valori diversi, una serie in più
    doc = client.get(f"/api/gym/sessions/{s['id']}").json()
    put = {k: doc[k] for k in ("template_id", "name", "started_at", "status", "notes")}
    put["exercises"] = [{k: e[k] for k in ("exercise_id", "block_index", "block_kind", "rest_s", "notes", "sets")} for e in doc["exercises"]]
    first = put["exercises"][0]["sets"][1]
    first.update(status="done", reps=10, weight_kg=72.5, completed_at=z(datetime.now(timezone.utc)))
    put["exercises"][0]["sets"].append({"id": str(uuid.uuid4()), "target_reps": 6, "target_weight_kg": 75})
    saved = client.put(f"/api/gym/sessions/{s['id']}", json=put).json()
    assert saved["sets_done"] == 1 and len(saved["exercises"][0]["sets"]) == 4
    assert client.put(f"/api/gym/sessions/{s['id']}", json=put).json()["sets_total"] == saved["sets_total"]  # idempotente
    assert client.get(f"/api/gym/templates/{t['id']}").json()["set_count"] == 9                    # blueprint intatto

    # fine: niente attività Samsung sovrapposta -> ne crea una di tipo "workout"
    put["status"] = "completed"
    done = client.put(f"/api/gym/sessions/{s['id']}", json=put).json()
    assert done["status"] == "completed" and done["run_id"]
    run = client.get(f"/api/runs/{done['run_id']}").json()
    assert run["exercise_type"] == "workout" and run["gym_session"]["id"] == s["id"]
    assert client.put(f"/api/gym/templates/{t['id']}", json=BLUEPRINT).status_code == 200         # ora si può

    # aggiorna il blueprint con quanto fatto
    updated = client.post(f"/api/gym/sessions/{s['id']}/to-template", json={"template_id": t["id"]}).json()
    bench = updated["blocks"][0]["exercises"][0]["sets"]
    assert len(bench) == 4 and bench[1]["reps"] == 10 and bench[1]["weight_kg"] == 72.5

    # scartata/eliminata: l'attività creata dalla palestra sparisce
    assert client.delete(f"/api/gym/sessions/{s['id']}").status_code == 200
    assert client.get(f"/api/runs/{done['run_id']}").status_code == 404


def test_links_overlapping_samsung_workout_and_heart_rate(client):
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=2)
    samsung = make_run("sh-strength", start=start, km=0.001, pace_s=3_600_000, with_route=False)
    samsung.update(exercise_type="strength", end_time=z(start + timedelta(minutes=60)), distance_m=None,
                   hr=[{"t": z(start + timedelta(minutes=m)), "bpm": 100 + m} for m in range(60)])
    client.post("/api/ingest/runs", json={"runs": [samsung]})
    run_id = client.get("/api/activities?include_short=true").json()["activities"][0]["id"]

    sid = str(uuid.uuid4())
    doc = {"name": "Gambe", "started_at": z(start + timedelta(minutes=2)), "ended_at": z(start + timedelta(minutes=58)),
           "status": "completed", "source": "android",
           "exercises": [{"exercise_id": "Barbell_Squat", "sets": [
               {"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 100,
                "started_at": z(start + timedelta(minutes=10)), "completed_at": z(start + timedelta(minutes=12))}]}]}
    out = client.put(f"/api/gym/sessions/{sid}", json=doc).json()
    assert out["run_id"] == run_id                                         # nessuna attività nuova
    s = out["exercises"][0]["sets"][0]
    assert s["hr_avg"] == 111 and s["hr_max"] == 112                       # campioni tra il minuto 10 e 12
    assert len(client.get("/api/activities?include_short=true").json()["activities"]) == 1

    # record: una sessione successiva più pesante
    sid2 = str(uuid.uuid4())
    doc2 = {**doc, "started_at": z(start + timedelta(minutes=70)), "ended_at": z(start + timedelta(minutes=100)),
            "exercises": [{"exercise_id": "Barbell_Squat", "sets": [{"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 110}]}]}
    out2 = client.put(f"/api/gym/sessions/{sid2}", json=doc2).json()
    assert out2["records"] == [{"exercise_id": "Barbell_Squat", "name": "Squat con bilanciere", "e1rm": 128.3,
                                "set": "5 × 110 kg", "previous": 116.7}]
    hist = client.get("/api/gym/exercises/Barbell_Squat").json()["history"]
    assert hist["best"]["e1rm"] == 128.3 and len(hist["sessions"]) == 2
    prog = client.get("/api/gym/progress").json()
    assert prog["sessions"] == 2 and prog["muscles_7"][0]["muscle_it"] == "quadricipiti"
    assert client.get(f"/api/gym/sessions/{sid2}").json()["last"]["Barbell_Squat"] == "5 × 110 kg"


def test_current_exercise_is_kept_for_resuming_on_another_device(client):
    """La dashboard salva l'esercizio a cui è arrivata (cur_ex): l'orologio riprende da lì, e viceversa."""
    sid = str(uuid.uuid4())
    ex = lambda: {"exercise_id": "Barbell_Squat", "sets": [{"id": str(uuid.uuid4())}]}
    doc = {"started_at": "2026-11-10T18:00:00", "exercises": [ex(), ex(), ex()], "cur_ex": 1}
    assert client.put(f"/api/gym/sessions/{sid}", json=doc).json()["cur_ex"] == 1
    assert client.get("/api/gym/sessions/active").json()["session"]["cur_ex"] == 1
    client.put(f"/api/gym/sessions/{sid}", json={**doc, "cur_ex": -1, "source": "wear"})        # tutti finiti
    assert client.get("/api/gym/sessions/active").json()["session"]["cur_ex"] == -1
    client.put(f"/api/gym/sessions/{sid}", json={**doc, "cur_ex": 7})                           # fuori elenco: ignorato
    assert client.get("/api/gym/sessions/active").json()["session"]["cur_ex"] is None


def test_revision_and_stale_copy_keeps_sets_done_elsewhere(client):
    """Dashboard e orologio guardano la revisione; una copia vecchia non riporta «da fare» le serie fatte altrove."""
    assert client.get("/api/gym/sessions/active/rev").json() == {"id": None, "rev": None}
    sid, a, b = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    doc = {"started_at": "2026-11-10T18:00:00", "exercises": [{"exercise_id": "Barbell_Squat", "sets": [{"id": a}, {"id": b}]}]}
    r1 = client.put(f"/api/gym/sessions/{sid}", json=doc).json()["rev"]
    assert client.get("/api/gym/sessions/active/rev").json() == {"id": sid, "rev": r1}
    # l'orologio completa la prima serie partendo da r1
    watch = {**doc, "rev": r1, "exercises": [{"exercise_id": "Barbell_Squat", "sets": [
        {"id": a, "status": "done", "reps": 5, "weight_kg": 100}, {"id": b}]}]}
    r2 = client.put(f"/api/gym/sessions/{sid}", json=watch).json()["rev"]
    assert r2 == r1 + 1
    # la dashboard, ancora su r1, cambia i kg della seconda: la prima resta fatta
    web = {**doc, "rev": r1, "exercises": [{"exercise_id": "Barbell_Squat", "sets": [
        {"id": a}, {"id": b, "target_weight_kg": 105}]}]}
    out = client.put(f"/api/gym/sessions/{sid}", json=web).json()
    sets = out["exercises"][0]["sets"]
    assert out["rev"] == r2 + 1 and sets[0]["status"] == "done" and sets[0]["weight_kg"] == 100
    assert sets[1]["target_weight_kg"] == 105
    # chi è aggiornato può riaprire una serie
    reopen = {**doc, "rev": out["rev"]}
    assert client.put(f"/api/gym/sessions/{sid}", json=reopen).json()["exercises"][0]["sets"][0]["status"] == "planned"


def test_history_for_the_watch(client):
    """Storico dell'orologio: solo gli allenamenti completati, con le sole serie fatte."""
    done = str(uuid.uuid4())
    sets = [{"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 100}, {"id": str(uuid.uuid4()), "target_reps": 5}]
    client.put(f"/api/gym/sessions/{done}", json={"name": "Gambe", "started_at": "2026-11-10T18:00:00Z", "ended_at": "2026-11-10T19:00:00Z",
                                                  "status": "completed", "exercises": [{"exercise_id": "Barbell_Squat", "sets": sets}]})
    client.put(f"/api/gym/sessions/{uuid.uuid4()}", json={"started_at": "2026-11-11T18:00:00Z", "exercises": []})   # in corso
    h = client.get("/api/gym/sessions/history").json()["sessions"]
    assert [x["id"] for x in h] == [done]
    assert h[0]["exercises"] == [{"name": "Squat con bilanciere", "block_index": 0, "block_kind": "straight",
                                  "sets": [{"set_type": "normal", "reps": 5, "weight_kg": 100, "status": "done", "n": 0}]}]
    assert h[0]["sets_done"] == 1 and h[0]["duration_s"] > 0 and isinstance(h[0]["hr"], list)


def test_put_session_validation(client):
    sid = str(uuid.uuid4())
    base = {"started_at": "2026-11-10T18:00:00", "exercises": [{"exercise_id": "Barbell_Squat", "sets": []}]}
    assert client.put("/api/gym/sessions/non-uuid", json=base).status_code == 400
    assert client.put(f"/api/gym/sessions/{sid}", json={**base, "exercises": [{"exercise_id": "Boh"}]}).status_code == 400
    dup = str(uuid.uuid4())
    twice = {**base, "exercises": [{"exercise_id": "Barbell_Squat", "sets": [{"id": dup}, {"id": dup}]}]}
    assert client.put(f"/api/gym/sessions/{sid}", json=twice).status_code == 422
    assert client.put(f"/api/gym/sessions/{sid}", json=base, headers={"Authorization": ""}).status_code == 401


def test_measurements_and_private_media(client, tmp_path, monkeypatch):
    m = client.post("/api/gym/measurements", json={"kind": "waist", "value": 82.5}).json()
    assert m["label"] == "Vita" and m["unit"] == "cm"
    assert client.post("/api/gym/measurements", json={"kind": "orecchio", "value": 5}).status_code == 400
    assert len(client.get("/api/gym/measurements").json()["measurements"]) == 1
    client.delete(f"/api/gym/measurements/{m['id']}")

    files = {"file": ("foto.jpg", io.BytesIO(b"\xff\xd8\xff fake jpeg"), "image/jpeg")}
    up = client.post("/api/gym/media", files=files, data={"tag": "fronte"}).json()
    assert up["kind"] == "photo" and up["tag"] == "fronte"
    assert client.get(f"/api/gym/media/{up['id']}/file").content.startswith(b"\xff\xd8")
    # le foto non sono mai pubbliche, nemmeno in lettura
    assert client.get(f"/api/gym/media/{up['id']}/file", headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/gym/media", headers={"Authorization": ""}).status_code == 401
    bad = {"file": ("x.exe", io.BytesIO(b"MZ"), "application/octet-stream")}
    assert client.post("/api/gym/media", files=bad).status_code == 400
    assert not (config.DATA_DIR / "media" / "progress" / "x.exe").exists()
    client.delete(f"/api/gym/media/{up['id']}")
    assert list((config.DATA_DIR / "media" / "progress").iterdir()) == []


def test_samsung_workout_arriving_later_takes_over_the_link(client):
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=3)
    sid = str(uuid.uuid4())
    doc = {"name": "Spalle", "started_at": z(start), "ended_at": z(start + timedelta(minutes=50)), "status": "completed",
           "exercises": [{"exercise_id": "Side_Lateral_Raise", "sets": [
               {"id": str(uuid.uuid4()), "status": "done", "reps": 12, "weight_kg": 8,
                "started_at": z(start + timedelta(minutes=5)), "completed_at": z(start + timedelta(minutes=6))}]}]}
    gym_run = client.put(f"/api/gym/sessions/{sid}", json=doc).json()["run_id"]
    assert client.get(f"/api/runs/{gym_run}").json()["exercise_type"] == "workout"

    # l'orologio sincronizza dopo: allenamento di forza sovrapposto, con la FC
    w = make_run("sh-later", start=start - timedelta(minutes=1), km=0.001, pace_s=3_600_000, with_route=False)
    w.update(exercise_type="strength", end_time=z(start + timedelta(minutes=52)), distance_m=None,
             hr=[{"t": z(start + timedelta(minutes=m)), "bpm": 90 + m} for m in range(52)])
    client.post("/api/ingest/runs", json={"runs": [w]})
    acts = client.get("/api/activities?include_short=true").json()["activities"]
    assert len(acts) == 1 and acts[0]["exercise_type"] == "workout" and acts[0]["title"] == "Spalle"
    s = client.get(f"/api/gym/sessions/{sid}").json()
    assert s["run_id"] == acts[0]["id"] and s["exercises"][0]["sets"][0]["hr_max"] == 96
    assert client.get(f"/api/runs/{gym_run}").status_code == 404


def test_save_structure_from_active_session(client):
    """«Salva programma» durante l'allenamento: aggiorna il blueprint (o ne crea uno) e la sessione riparte da lì."""
    t = client.post("/api/gym/templates", json=BLUEPRINT).json()
    s = client.post("/api/gym/sessions", json={"template_id": t["id"]}).json()
    doc = client.get(f"/api/gym/sessions/{s['id']}").json()
    put = {k: doc[k] for k in ("template_id", "name", "started_at", "status", "notes")}
    put["exercises"] = [{k: e[k] for k in ("exercise_id", "block_index", "block_kind", "rest_s", "notes", "sets")} for e in doc["exercises"]]
    bench = put["exercises"][0]["sets"]
    bench[2].update(target_reps=6, target_weight_kg=75)
    bench[1].update(status="skipped")                                    # saltata oggi: resta nella struttura
    put["exercises"][0]["sets"].append({"id": str(uuid.uuid4()), "target_reps": 5, "target_weight_kg": 80})
    put["exercises"][0]["block_name"] = "Petto"                         # blocco rinominato durante l'allenamento
    client.put(f"/api/gym/sessions/{s['id']}", json=put)
    assert client.get(f"/api/gym/sessions/{s['id']}").json()["exercises"][0]["block_name"] == "Petto"

    # gli altri blueprint restano bloccati, questo si aggiorna
    assert client.put(f"/api/gym/templates/{t['id']}", json=BLUEPRINT).status_code == 409
    out = client.post(f"/api/gym/sessions/{s['id']}/to-template", json={"template_id": t["id"]}).json()
    sets = out["blocks"][0]["exercises"][0]["sets"]
    assert [(x["reps"], x["weight_kg"]) for x in sets] == [(10, 40), (8, 70), (6, 75), (5, 80)]
    # circuito: ogni serie è un giro, il programma tiene tutte le serie con un giro solo
    assert out["blocks"][1]["kind"] == "circuit" and out["blocks"][1]["rounds"] == 1 and out["name"] == "Spinta A"
    assert [len(e["sets"]) for e in out["blocks"][1]["exercises"]] == [3, 3]
    assert out["blocks"][0]["name"] == "Petto"
    active = client.get("/api/gym/sessions/active").json()["session"]
    assert active["status"] == "in_progress"
    assert len(active["template_blocks"][0]["exercises"][0]["sets"]) == 4   # le modifiche ora si contano da qui

    # allenamento libero: crea un programma nuovo e la sessione ci si collega
    client.put(f"/api/gym/sessions/{s['id']}", json={**put, "status": "discarded"})
    free = client.post("/api/gym/sessions", json={}).json()
    fdoc = {"name": free["name"], "started_at": free["started_at"], "status": "in_progress", "exercises": [
        {"exercise_id": "Barbell_Squat", "block_index": 0, "sets": [{"id": str(uuid.uuid4()), "target_reps": 5, "target_weight_kg": 100}]}]}
    client.put(f"/api/gym/sessions/{free['id']}", json=fdoc)
    new = client.post(f"/api/gym/sessions/{free['id']}/to-template", json={"name": "Gambe"}).json()
    assert new["name"] == "Gambe" and new["exercise_count"] == 1
    assert client.get("/api/gym/sessions/active").json()["session"]["template_id"] == new["id"]


def test_generic_watch_activity_becomes_workout_and_stays_so(client):
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=3)
    watch = make_run("sh-other", start=start, km=0.001, pace_s=3_600_000, with_route=False)
    watch.update(exercise_type="other", end_time=z(start + timedelta(minutes=50)), distance_m=None)
    client.post("/api/ingest/runs", json={"runs": [watch]})
    sid = str(uuid.uuid4())
    t1, t2 = start + timedelta(minutes=10), start + timedelta(minutes=13)
    doc = {"name": "Allenamento libero", "started_at": z(start), "ended_at": z(start + timedelta(minutes=49)),
           "status": "completed", "rpe": 7, "exercises": [{"exercise_id": "Barbell_Squat", "sets": [
               {"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 100, "completed_at": z(t1)},
               {"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 100, "completed_at": z(t2),
                "rest_taken_s": 150}]}]}
    out = client.put(f"/api/gym/sessions/{sid}", json=doc).json()
    assert [s["rest_taken_s"] for s in out["exercises"][0]["sets"]] == [None, 150]       # recupero salvato
    act = client.get(f"/api/runs/{out['run_id']}").json()
    assert act["exercise_type"] == "workout" and act["gym_session"]["id"] == sid
    # l'orologio risincronizza la stessa attività come "altro": resta palestra
    client.post("/api/ingest/runs", json={"runs": [watch]})
    assert client.get(f"/api/runs/{out['run_id']}").json()["exercise_type"] == "workout"
    assert client.get("/api/gym/sessions?limit=1").json()["sessions"][0]["rpe"] == 7


def test_bulgarian_split_squat_is_findable(client):
    found = client.get("/api/gym/exercises?q=bulgaro").json()["exercises"]
    names = {e["id"]: e["name"] for e in found}
    assert names.get("Split_Squat_with_Dumbbells") == "Affondo bulgaro con manubri"
    assert "Smith_Single-Leg_Split_Squat" in names


def _watch_run(ext, start, minutes, kind="other", hr=None, calories=None):
    r = {"external_id": ext, "source": "health_connect", "start_time": z(start),
         "end_time": z(start + timedelta(minutes=minutes)), "exercise_type": kind}
    if hr is not None:
        r["hr"] = [{"t": z(start + timedelta(minutes=m)), "bpm": hr + m % 10} for m in range(minutes)]
    if calories is not None:
        r["calories"] = calories
    return r


def _done_session(start, minutes, **extra):
    t = start + timedelta(minutes=minutes // 2)
    return {"name": "Petto", "started_at": z(start), "ended_at": z(start + timedelta(minutes=minutes)),
            "status": "completed", "source": "wear", "exercises": [{"exercise_id": "Barbell_Squat", "sets": [
                {"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 100,
                 "started_at": z(t - timedelta(minutes=1)), "completed_at": z(t)}]}], **extra}


def test_link_needs_80_percent_of_the_longer_interval(client):
    base = datetime.now(timezone.utc).replace(microsecond=0, second=0) - timedelta(days=3)
    cases = [  # (inizio sessione rispetto all'orologio, durata sessione, collegata?)
        (timedelta(minutes=-5), 60, True),      # palestra partita 5 min prima: 55/60
        (timedelta(minutes=5), 60, True),       # orologio partito prima: 55/60
        (timedelta(0), 76, False),              # 60/76 = 79%
        (timedelta(minutes=-13), 60, False),    # 47/60
    ]
    for i, (shift, minutes, linked) in enumerate(cases):
        start = base + timedelta(days=i * 0.25)
        client.post("/api/ingest/runs", json={"runs": [_watch_run(f"o{i}", start, 60)]})
        out = client.put(f"/api/gym/sessions/{uuid.uuid4()}", json=_done_session(start + shift, minutes)).json()
        act = client.get(f"/api/runs/{out['run_id']}").json()
        assert act["exercise_type"] == "workout" and act["title"] == "Petto"
        assert ("health_connect" in act["sources"]) is linked, (shift, minutes)


def test_walk_inside_the_session_is_not_linked(client):
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=2)
    client.post("/api/ingest/runs", json={"runs": [_watch_run("walk", start, 58, kind="walking")]})
    out = client.put(f"/api/gym/sessions/{uuid.uuid4()}", json=_done_session(start, 60)).json()
    assert client.get(f"/api/runs/{out['run_id']}").json()["sources"] == ["gym"]


def test_watch_app_data_becomes_the_activity(client):
    start = datetime.now(timezone.utc).replace(microsecond=0, second=0) - timedelta(days=1)
    ms = int(start.timestamp() * 1000)
    hr = [[ms + i * 5000, 100 + i % 40] for i in range(60 * 12)]          # un punto ogni 5 s per un'ora
    sid = str(uuid.uuid4())
    doc = _done_session(start, 60, hr=hr + [[ms, 999]], calories=310.5, active_s=3300)
    out = client.put(f"/api/gym/sessions/{sid}", json=doc).json()
    act = client.get(f"/api/runs/{out['run_id']}").json()
    assert act["exercise_type"] == "workout" and act["sources"] == ["gym"]
    assert len(act["hr"]) == 600                                            # 720 campioni, ridotti per il grafico
    assert act["max_hr"] == 139 and act["calories"] == 310.5 and act["duration_s"] == 3300
    assert out["exercises"][0]["sets"][0]["hr_avg"] is not None             # FC della serie dai campioni
    # di nuovo dall'orologio: nessun duplicato; dalla dashboard (senza dati dell'orologio): restano
    client.put(f"/api/gym/sessions/{sid}", json=doc)
    client.put(f"/api/gym/sessions/{sid}", json={k: v for k, v in doc.items() if k not in ("hr", "calories", "active_s")})
    again = client.get(f"/api/runs/{out['run_id']}").json()
    assert len(again["hr"]) == 600 and again["calories"] == 310.5 and again["duration_s"] == 3300
    from sqlmodel import Session, func, select

    from app.db import get_engine
    from app.models import HrSample
    with Session(get_engine()) as s:
        assert s.exec(select(func.count()).where(HrSample.run_id == out["run_id"])).one() == 720
    assert len(client.get("/api/activities?include_short=true").json()["activities"]) == 1


def test_samsung_data_wins_watch_app_fills_the_gaps(client):
    start = datetime.now(timezone.utc).replace(microsecond=0, second=0) - timedelta(days=1)
    ms = int(start.timestamp() * 1000)
    hr = [[ms + i * 5000, 150] for i in range(700)]
    client.post("/api/ingest/runs", json={"runs": [_watch_run("full", start, 60, hr=100, calories=400)]})
    out = client.put(f"/api/gym/sessions/{uuid.uuid4()}", json=_done_session(start, 58, hr=hr, calories=200)).json()
    act = client.get(f"/api/runs/{out['run_id']}").json()
    assert act["calories"] == 400 and act["max_hr"] == 109                  # dati di Samsung, non sovrascritti

    later = start + timedelta(hours=4)
    client.post("/api/ingest/runs", json={"runs": [_watch_run("bare", later, 60)]})
    out = client.put(f"/api/gym/sessions/{uuid.uuid4()}",
                     json=_done_session(later, 58, hr=[[int(later.timestamp() * 1000) + i * 5000, 150] for i in range(700)],
                                        calories=200)).json()
    act = client.get(f"/api/runs/{out['run_id']}").json()
    assert act["exercise_type"] == "workout" and act["calories"] == 200 and act["max_hr"] == 150


def test_samsung_activity_arriving_later_gets_the_watch_app_heart_rate(client):
    start = datetime.now(timezone.utc).replace(microsecond=0, second=0) - timedelta(days=1)
    ms = int(start.timestamp() * 1000)
    out = client.put(f"/api/gym/sessions/{uuid.uuid4()}",
                     json=_done_session(start, 60, hr=[[ms + i * 5000, 120] for i in range(720)], calories=250)).json()
    client.post("/api/ingest/runs", json={"runs": [_watch_run("late", start + timedelta(minutes=2), 60)]})
    acts = client.get("/api/activities?include_short=true").json()["activities"]
    assert len(acts) == 1 and acts[0]["id"] != out["run_id"]
    act = client.get(f"/api/runs/{acts[0]['id']}").json()
    assert act["exercise_type"] == "workout" and len(act["hr"]) == 600 and act["calories"] == 250
