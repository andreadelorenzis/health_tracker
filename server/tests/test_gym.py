"""Workout tracker: exercises, blueprints, sessions, link to activities, measurements, media."""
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
    assert client.get("/api/gym/exercises?q=bench press").json()["exercises"]          # in English too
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
    assert client.delete("/api/gym/exercises/Barbell_Squat").status_code == 400          # custom ones only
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
    assert [len(e["sets"]) for e in s["exercises"]] == [3, 3, 3]               # superset: one set per round
    assert [x["round"] for x in s["exercises"][1]["sets"]] == [1, 2, 3]
    active = client.get("/api/gym/sessions/active").json()["session"]
    assert active["template_blocks"][1]["kind"] == "superset" and active["template_blocks"][1]["rounds"] == 3
    assert s["exercises"][0]["sets"][0]["set_type"] == "warmup" and s["exercises"][0]["sets"][1]["rest_s"] == 120

    # during the workout blueprints are not touched, and no second session is opened
    assert client.put(f"/api/gym/templates/{t['id']}", json=BLUEPRINT).status_code == 409
    assert client.post("/api/gym/templates", json=BLUEPRINT).status_code == 409
    assert client.post("/api/gym/sessions", json={}).status_code == 409

    # session edit: set done with different values, one more set
    doc = client.get(f"/api/gym/sessions/{s['id']}").json()
    put = {k: doc[k] for k in ("template_id", "name", "started_at", "status", "notes")}
    put["exercises"] = [{k: e[k] for k in ("exercise_id", "block_index", "block_kind", "rest_s", "notes", "sets")} for e in doc["exercises"]]
    first = put["exercises"][0]["sets"][1]
    first.update(status="done", reps=10, weight_kg=72.5, completed_at=z(datetime.now(timezone.utc)))
    put["exercises"][0]["sets"].append({"id": str(uuid.uuid4()), "target_reps": 6, "target_weight_kg": 75})
    saved = client.put(f"/api/gym/sessions/{s['id']}", json=put).json()
    assert saved["sets_done"] == 1 and len(saved["exercises"][0]["sets"]) == 4
    assert client.put(f"/api/gym/sessions/{s['id']}", json=put).json()["sets_total"] == saved["sets_total"]  # idempotent
    assert client.get(f"/api/gym/templates/{t['id']}").json()["set_count"] == 9                    # blueprint untouched

    # end: no overlapping Samsung activity -> creates one of type "workout"
    put["status"] = "completed"
    done = client.put(f"/api/gym/sessions/{s['id']}", json=put).json()
    assert done["status"] == "completed" and done["run_id"]
    run = client.get(f"/api/runs/{done['run_id']}").json()
    assert run["exercise_type"] == "workout" and run["gym_session"]["id"] == s["id"]
    assert client.put(f"/api/gym/templates/{t['id']}", json=BLUEPRINT).status_code == 200         # now it is allowed

    # updates the blueprint with what was done
    updated = client.post(f"/api/gym/sessions/{s['id']}/to-template", json={"template_id": t["id"]}).json()
    bench = updated["blocks"][0]["exercises"][0]["sets"]
    assert len(bench) == 4 and bench[1]["reps"] == 10 and bench[1]["weight_kg"] == 72.5

    # discarded/deleted: the activity created by the gym disappears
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
    assert out["run_id"] == run_id                                         # no new activity
    s = out["exercises"][0]["sets"][0]
    assert s["hr_avg"] == 111 and s["hr_max"] == 112                       # samples between minute 10 and 12
    assert len(client.get("/api/activities?include_short=true").json()["activities"]) == 1

    # record: a later, heavier session
    sid2 = str(uuid.uuid4())
    doc2 = {**doc, "started_at": z(start + timedelta(minutes=70)), "ended_at": z(start + timedelta(minutes=100)),
            "exercises": [{"exercise_id": "Barbell_Squat", "sets": [{"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 110}]}]}
    out2 = client.put(f"/api/gym/sessions/{sid2}", json=doc2).json()
    rec = out2["records"][0]
    assert (rec["exercise_id"], rec["name"], rec["e1rm"], rec["set"], rec["kind"], rec["previous"]) ==         ("Barbell_Squat", "Squat con bilanciere", 128.3, "5 × 110 kg", "weight", 100)
    hist = client.get("/api/gym/exercises/Barbell_Squat").json()["history"]
    assert hist["best"]["e1rm"] == 128.3 and len(hist["sessions"]) == 2
    prog = client.get("/api/gym/progress").json()
    assert prog["sessions"] == 2 and prog["muscles_7"][0]["muscle_it"] == "quadricipiti"
    assert client.get(f"/api/gym/sessions/{sid2}").json()["last"]["Barbell_Squat"] == "5 × 110 kg"


def test_current_exercise_is_kept_for_resuming_on_another_device(client):
    """The dashboard saves the exercise it reached (cur_ex): the watch resumes from there, and vice versa."""
    sid = str(uuid.uuid4())
    ex = lambda: {"exercise_id": "Barbell_Squat", "sets": [{"id": str(uuid.uuid4())}]}
    doc = {"started_at": "2026-11-10T18:00:00", "exercises": [ex(), ex(), ex()], "cur_ex": 1}
    assert client.put(f"/api/gym/sessions/{sid}", json=doc).json()["cur_ex"] == 1
    assert client.get("/api/gym/sessions/active").json()["session"]["cur_ex"] == 1
    client.put(f"/api/gym/sessions/{sid}", json={**doc, "cur_ex": -1, "source": "wear"})        # all finished
    assert client.get("/api/gym/sessions/active").json()["session"]["cur_ex"] == -1
    client.put(f"/api/gym/sessions/{sid}", json={**doc, "cur_ex": 7})                           # not in the list: ignored
    assert client.get("/api/gym/sessions/active").json()["session"]["cur_ex"] is None


def test_revision_and_stale_copy_keeps_sets_done_elsewhere(client):
    """Dashboard and watch watch the revision; an old copy does not bring back to «to do» sets done elsewhere."""
    assert client.get("/api/gym/sessions/active/rev").json() == {"id": None, "rev": None}
    sid, a, b = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    doc = {"started_at": "2026-11-10T18:00:00", "exercises": [{"exercise_id": "Barbell_Squat", "sets": [{"id": a}, {"id": b}]}]}
    r1 = client.put(f"/api/gym/sessions/{sid}", json=doc).json()["rev"]
    assert client.get("/api/gym/sessions/active/rev").json() == {"id": sid, "rev": r1}
    # the watch completes the first set starting from r1
    watch = {**doc, "rev": r1, "exercises": [{"exercise_id": "Barbell_Squat", "sets": [
        {"id": a, "status": "done", "reps": 5, "weight_kg": 100}, {"id": b}]}]}
    r2 = client.put(f"/api/gym/sessions/{sid}", json=watch).json()["rev"]
    assert r2 == r1 + 1
    # the dashboard, still on r1, changes the kg of the second: the first stays done
    web = {**doc, "rev": r1, "exercises": [{"exercise_id": "Barbell_Squat", "sets": [
        {"id": a}, {"id": b, "target_weight_kg": 105}]}]}
    out = client.put(f"/api/gym/sessions/{sid}", json=web).json()
    sets = out["exercises"][0]["sets"]
    assert out["rev"] == r2 + 1 and sets[0]["status"] == "done" and sets[0]["weight_kg"] == 100
    assert sets[1]["target_weight_kg"] == 105
    # whoever is up to date can reopen a set
    reopen = {**doc, "rev": out["rev"]}
    assert client.put(f"/api/gym/sessions/{sid}", json=reopen).json()["exercises"][0]["sets"][0]["status"] == "planned"


def test_history_for_the_watch(client):
    """Watch history: only completed workouts, with only the sets done."""
    done = str(uuid.uuid4())
    sets = [{"id": str(uuid.uuid4()), "status": "done", "reps": 5, "weight_kg": 100}, {"id": str(uuid.uuid4()), "target_reps": 5}]
    client.put(f"/api/gym/sessions/{done}", json={"name": "Gambe", "started_at": "2026-11-10T18:00:00Z", "ended_at": "2026-11-10T19:00:00Z",
                                                  "status": "completed", "exercises": [{"exercise_id": "Barbell_Squat", "sets": sets}]})
    client.put(f"/api/gym/sessions/{uuid.uuid4()}", json={"started_at": "2026-11-11T18:00:00Z", "exercises": []})   # in progress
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
    # photos are never public, not even for reading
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

    # the watch syncs afterwards: overlapping strength workout, with HR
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
    """«Salva programma» during the workout: updates the blueprint (or creates one) and the session restarts from there."""
    t = client.post("/api/gym/templates", json=BLUEPRINT).json()
    s = client.post("/api/gym/sessions", json={"template_id": t["id"]}).json()
    doc = client.get(f"/api/gym/sessions/{s['id']}").json()
    put = {k: doc[k] for k in ("template_id", "name", "started_at", "status", "notes")}
    put["exercises"] = [{k: e[k] for k in ("exercise_id", "block_index", "block_kind", "rest_s", "notes", "sets")} for e in doc["exercises"]]
    bench = put["exercises"][0]["sets"]
    bench[2].update(target_reps=6, target_weight_kg=75)
    bench[1].update(status="skipped")                                    # skipped today: it stays in the structure
    put["exercises"][0]["sets"].append({"id": str(uuid.uuid4()), "target_reps": 5, "target_weight_kg": 80})
    put["exercises"][0]["block_name"] = "Petto"                         # block renamed during the workout
    client.put(f"/api/gym/sessions/{s['id']}", json=put)
    assert client.get(f"/api/gym/sessions/{s['id']}").json()["exercises"][0]["block_name"] == "Petto"

    # the other blueprints stay locked, this one gets updated
    assert client.put(f"/api/gym/templates/{t['id']}", json=BLUEPRINT).status_code == 409
    out = client.post(f"/api/gym/sessions/{s['id']}/to-template", json={"template_id": t["id"]}).json()
    sets = out["blocks"][0]["exercises"][0]["sets"]
    assert [(x["reps"], x["weight_kg"]) for x in sets] == [(10, 40), (8, 70), (6, 75), (5, 80)]
    # circuit: each set is a round, the program keeps all the sets with a single round
    assert out["blocks"][1]["kind"] == "circuit" and out["blocks"][1]["rounds"] == 1 and out["name"] == "Spinta A"
    assert [len(e["sets"]) for e in out["blocks"][1]["exercises"]] == [3, 3]
    assert out["blocks"][0]["name"] == "Petto"
    active = client.get("/api/gym/sessions/active").json()["session"]
    assert active["status"] == "in_progress"
    assert len(active["template_blocks"][0]["exercises"][0]["sets"]) == 4   # changes are now counted from here

    # free workout: creates a new program and the session links to it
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
    assert [s["rest_taken_s"] for s in out["exercises"][0]["sets"]] == [None, 150]       # rest saved
    act = client.get(f"/api/runs/{out['run_id']}").json()
    assert act["exercise_type"] == "workout" and act["gym_session"]["id"] == sid
    # the watch re-syncs the same activity as "other": it stays gym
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
    cases = [  # (session start relative to the watch, session duration, linked?)
        (timedelta(minutes=-5), 60, True),      # gym started 5 min earlier: 55/60
        (timedelta(minutes=5), 60, True),       # watch started earlier: 55/60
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
    hr = [[ms + i * 5000, 100 + i % 40] for i in range(60 * 12)]          # one point every 5 s for an hour
    sid = str(uuid.uuid4())
    doc = _done_session(start, 60, hr=hr + [[ms, 999]], calories=310.5, active_s=3300)
    out = client.put(f"/api/gym/sessions/{sid}", json=doc).json()
    act = client.get(f"/api/runs/{out['run_id']}").json()
    assert act["exercise_type"] == "workout" and act["sources"] == ["gym"]
    assert len(act["hr"]) == 600                                            # 720 samples, downsampled for the chart
    assert act["max_hr"] == 139 and act["calories"] == 310.5 and act["duration_s"] == 3300
    assert out["exercises"][0]["sets"][0]["hr_avg"] is not None             # set HR from the samples
    # again from the watch: no duplicate; from the dashboard (without watch data): they stay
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
    assert act["calories"] == 400 and act["max_hr"] == 109                  # Samsung data, not overwritten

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


def _workout(client, day, sets, status="completed", exercise="Barbell_Squat"):
    sid = str(uuid.uuid4())
    body = [{"id": str(uuid.uuid4()), "status": "done", **x} for x in sets]
    out = client.put(f"/api/gym/sessions/{sid}", json={"name": "Gambe", "started_at": f"{day}T18:00:00Z",
                                                       "ended_at": f"{day}T19:00:00Z" if status == "completed" else None,
                                                       "status": status, "exercises": [{"exercise_id": exercise, "sets": body}]})
    assert out.status_code == 200, out.text
    return sid, out.json()


def test_personal_records_like_gym_apps(client):
    """Records as in Strong/Hevy: heaviest weight, more reps at the same weight, 1RM, set volume; not the first time."""
    _, first = _workout(client, "2026-11-02", [{"reps": 5, "weight_kg": 100}, {"set_type": "warmup", "reps": 10, "weight_kg": 140}])
    assert first["records"] == []                                            # first time: nothing to beat; warm-ups ignored

    _, same = _workout(client, "2026-11-04", [{"reps": 5, "weight_kg": 100}])
    assert same["records"] == []                                             # equal is not a record

    _, more_reps = _workout(client, "2026-11-06", [{"reps": 6, "weight_kg": 100}])
    r = more_reps["records"][0]
    assert r["kind"] == "reps" and r["set"] == "6 × 100 kg" and r["previous"] == 5
    assert r["kinds"] == ["reps", "e1rm", "volume"]

    _, heavier = _workout(client, "2026-11-09", [{"reps": 3, "weight_kg": 105}, {"reps": 2, "weight_kg": 110}])
    r = heavier["records"][0]
    assert r["kind"] == "weight" and r["set"] == "2 × 110 kg" and r["previous_text"] == "100 kg"
    assert len(r["sets"]) == 2                                               # both sets went up in weight

    _, lighter = _workout(client, "2026-11-11", [{"reps": 4, "weight_kg": 105}])
    assert lighter["records"][0]["kind"] == "reps"                           # 4 reps at 105 beats the 3 done before

    # bodyweight: most reps
    _workout(client, "2026-11-02", [{"reps": 8}], exercise="Pullups")
    _, pull = _workout(client, "2026-11-12", [{"reps": 10}], exercise="Pullups")
    assert pull["records"][0]["kind"] == "reps" and pull["records"][0]["set"] == "10 ripetizioni"

    # exercise page: bests, the days the weight went up, best weight per number of reps
    h = client.get("/api/gym/exercises/Barbell_Squat").json()["history"]["records"]
    best = {b["kind"]: b for b in h["best"]}
    assert best["weight"]["value"] == 110 and best["weight"]["date"] == "2026-11-09"
    assert [(s["date"], s["weight_kg"], s["previous"]) for s in h["weight_steps"]] == [("2026-11-09", 110, 100), ("2026-11-02", 100, None)]
    assert {x["reps"]: x["weight_kg"] for x in h["rep_maxes"]} == {2: 110, 3: 105, 4: 105, 5: 100, 6: 100}

    # workout in progress: the bests before it, for the live check in workout mode
    sid, _ = _workout(client, "2026-11-13", [], status="in_progress")
    bests = client.get("/api/gym/sessions/active").json()["session"]["bests"]["Barbell_Squat"]
    assert bests["weight"] == 110 and bests["n"] == 6 and [110, 2] in bests["front"]


def test_no_record_against_sets_of_the_same_day_only(client):
    """After bodyweight squats, the first workout with a barbell beats nothing, not even its own first set."""
    _workout(client, "2026-11-02", [{"reps": 15}])
    _, out = _workout(client, "2026-11-05", [{"reps": 10, "weight_kg": 60}, {"reps": 10, "weight_kg": 80}])
    assert out["records"] == []
    _, nxt = _workout(client, "2026-11-08", [{"reps": 10, "weight_kg": 70}, {"reps": 10, "weight_kg": 85}])
    assert nxt["records"][0]["kind"] == "weight" and nxt["records"][0]["previous"] == 80
    assert [x["kinds"][0] for x in nxt["records"][0]["sets"]] == ["weight"]   # 70 kg beats nothing
