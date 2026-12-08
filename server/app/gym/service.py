"""Logic of gym blueprints, sessions, progress, measurements and media.

Rules:
- starting a session copies the blueprint: changes during the workout affect only the session;
- while a session is in progress, blueprints cannot be edited (409), from any client;
- a single session in progress at a time;
- sessions have a UUID chosen by the client and are saved with an idempotent upsert (offline sync).
"""
import json
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete
from sqlmodel import Session, select

from .. import config
from ..errors import Conflict, NotFound, ServiceError
from ..models import HrSample, Run, utcnow
from ..timeutil import iso, local, to_utc_naive
from .exercises import MUSCLES_IT, exercise_dict
from .models import (BodyMeasurement, Exercise, ProgressMedia, SessionExercise, SessionSet, WorkoutSession,
                     WorkoutTemplate)
from .schema import ExerciseDoc, SessionDoc, SetDoc, TemplateData, TemplateIn

SET_FIELDS = ("round", "set_type", "status", "target_reps", "target_reps_max", "target_weight_kg",
              "target_duration_s", "target_distance_m", "target_rpe", "rest_s", "rest_taken_s", "reps", "weight_kg", "duration_s",
              "distance_m", "rpe", "hr_avg", "hr_max", "notes")


def new_id() -> str:
    return str(uuid.uuid4())


def _utc(dt: datetime | None) -> datetime | None:
    """Datetime with timezone -> naive UTC; without timezone = local time (as for the other dashboard APIs)."""
    return None if dt is None else to_utc_naive(dt)


# ---------- blueprints ----------

def active_session(session: Session) -> WorkoutSession | None:
    return session.exec(select(WorkoutSession).where(WorkoutSession.status == "in_progress")
                        .order_by(WorkoutSession.started_at.desc())).first()


def assert_no_active(session: Session):
    if a := active_session(session):
        raise Conflict(f"C'è un allenamento in corso («{a.name}»): durante l'allenamento i blueprint non si "
                       "modificano. Modifica la sessione, oppure terminala prima.")


def _check_exercises(session: Session, blocks) -> None:
    ids = {e.exercise_id for b in blocks for e in b.exercises}
    have = set(session.exec(select(Exercise.id).where(Exercise.id.in_(ids))).all()) if ids else set()
    if missing := ids - have:
        raise ServiceError(f"Esercizi inesistenti: {', '.join(sorted(missing))}. Cercali con la ricerca esercizi.")


def _names(session: Session, ids) -> dict[str, Exercise]:
    ids = set(ids)
    return {e.id: e for e in session.exec(select(Exercise).where(Exercise.id.in_(ids))).all()} if ids else {}


def template_dict(session: Session, t: WorkoutTemplate) -> dict:
    data = json.loads(t.data or "{}")
    blocks = data.get("blocks", [])
    names = _names(session, [e["exercise_id"] for b in blocks for e in b["exercises"]])
    for b in blocks:
        for e in b["exercises"]:
            ex = names.get(e["exercise_id"])
            e["name"] = (ex.name_it or ex.name_en) if ex else e["exercise_id"]
    n_sets = sum(len(e["sets"]) * b.get("rounds", 1) for b in blocks for e in b["exercises"])
    return {"id": t.id, "name": t.name, "notes": t.notes, "archived": t.archived, "blocks": blocks,
            "exercise_count": sum(len(b["exercises"]) for b in blocks), "set_count": n_sets,
            "updated_at": iso(t.updated_at)}


def list_templates(session: Session, include_archived: bool = False) -> list[dict]:
    q = select(WorkoutTemplate).order_by(WorkoutTemplate.archived, WorkoutTemplate.name)
    if not include_archived:
        q = q.where(WorkoutTemplate.archived == False)  # noqa: E712
    return [template_dict(session, t) for t in session.exec(q).all()]


def get_template(session: Session, template_id: int) -> WorkoutTemplate:
    t = session.get(WorkoutTemplate, template_id)
    if not t:
        raise NotFound(f"Workout {template_id} non trovato")
    return t


def create_template(session: Session, data: TemplateIn, from_active: bool = False) -> dict:
    if not from_active:
        assert_no_active(session)
    _check_exercises(session, data.blocks)
    t = WorkoutTemplate(name=data.name, notes=data.notes,
                        data=TemplateData(blocks=data.blocks).model_dump_json())
    session.add(t)
    session.commit()
    session.refresh(t)
    return template_dict(session, t)


def update_template(session: Session, template_id: int, data: TemplateIn, from_active: bool = False) -> dict:
    if not from_active:
        assert_no_active(session)
    t = get_template(session, template_id)
    _check_exercises(session, data.blocks)
    t.name, t.notes = data.name, data.notes
    t.data = TemplateData(blocks=data.blocks).model_dump_json()
    t.updated_at = utcnow()
    session.add(t)
    session.commit()
    return template_dict(session, t)


def set_archived(session: Session, template_id: int, archived: bool) -> dict:
    assert_no_active(session)
    t = get_template(session, template_id)
    t.archived, t.updated_at = archived, utcnow()
    session.add(t)
    session.commit()
    return template_dict(session, t)


def duplicate_template(session: Session, template_id: int, name: str | None = None) -> dict:
    assert_no_active(session)
    t = get_template(session, template_id)
    copy = WorkoutTemplate(name=name or f"{t.name} (copia)", notes=t.notes, data=t.data)
    session.add(copy)
    session.commit()
    session.refresh(copy)
    return template_dict(session, copy)


def delete_template(session: Session, template_id: int) -> dict:
    assert_no_active(session)
    session.delete(get_template(session, template_id))
    session.commit()
    return {"deleted": template_id}


def restore_template(session: Session, snap: dict) -> dict:
    if t := session.get(WorkoutTemplate, snap["id"]):
        session.delete(t)
        session.flush()
    t = WorkoutTemplate.model_validate(snap)
    session.add(t)
    session.commit()
    return template_dict(session, t)


# ---------- sessions ----------

def _plan_from_template(data: dict) -> list[ExerciseDoc]:
    """Planned sets from the blueprint. In round-based blocks each exercise's sets repeat per round."""
    out = []
    for bi, b in enumerate(data.get("blocks", [])):
        rounds = b.get("rounds", 1) if b["kind"] != "straight" else 1
        for e in b["exercises"]:
            sets = []
            for r in range(1, rounds + 1):
                for s in e["sets"]:
                    sets.append(SetDoc(id=new_id(), round=r, set_type=s.get("type", "normal"),
                                       target_reps=s.get("reps"), target_reps_max=s.get("reps_max"),
                                       target_weight_kg=s.get("weight_kg"), target_duration_s=s.get("duration_s"),
                                       target_distance_m=s.get("distance_m"), target_rpe=s.get("rpe"),
                                       rest_s=s.get("rest_s") if s.get("rest_s") is not None else e.get("rest_s")))
            out.append(ExerciseDoc(exercise_id=e["exercise_id"], block_index=bi, block_kind=b["kind"],
                                   block_name=b.get("name", ""), rest_s=e.get("rest_s"), notes=e.get("notes", ""), sets=sets))
    return out


def start_session(session: Session, template_id: int | None = None, name: str | None = None,
                  session_id: str | None = None, source: str = "web") -> dict:
    if a := active_session(session):
        raise Conflict(f"C'è già un allenamento in corso («{a.name}»): terminalo o scartalo prima")
    t = get_template(session, template_id) if template_id else None
    data = json.loads(t.data) if t else {"blocks": []}
    doc = SessionDoc(template_id=t.id if t else None, name=name or (t.name if t else "Allenamento libero"),
                     started_at=datetime.now(config.LOCAL_TZ), source=source, exercises=_plan_from_template(data))
    return put_session(session, session_id or new_id(), doc, snapshot=t.data if t else "")


def _write_children(session: Session, session_id: str, exercises: list[ExerciseDoc]):
    old = session.exec(select(SessionExercise.id).where(SessionExercise.session_id == session_id)).all()
    if old:
        session.exec(delete(SessionSet).where(SessionSet.session_exercise_id.in_(old)))
        session.exec(delete(SessionExercise).where(SessionExercise.session_id == session_id))
    session.flush()
    for i, e in enumerate(exercises):
        se = SessionExercise(session_id=session_id, position=i, block_index=e.block_index, block_kind=e.block_kind,
                             block_name=e.block_name, exercise_id=e.exercise_id, rest_s=e.rest_s, notes=e.notes)
        session.add(se)
        session.flush()
        for j, s in enumerate(e.sets):
            session.add(SessionSet(id=s.id, session_exercise_id=se.id, position=j,
                                   started_at=_utc(s.started_at), completed_at=_utc(s.completed_at),
                                   **{k: getattr(s, k) for k in SET_FIELDS}))


def put_session(session: Session, session_id: str, doc: SessionDoc, snapshot: str | None = None) -> dict:
    """Creates or replaces a whole session (idempotent upsert by UUID)."""
    try:
        uuid.UUID(session_id)
    except ValueError as e:
        raise ServiceError("L'id della sessione deve essere un UUID") from e
    if doc.status == "in_progress":
        other = active_session(session)
        if other and other.id != session_id:
            raise Conflict(f"C'è già un allenamento in corso («{other.name}»)")
    ids = {e.exercise_id for e in doc.exercises}
    if missing := ids - set(_names(session, ids)):
        raise ServiceError(f"Esercizi inesistenti: {', '.join(sorted(missing))}")
    taken = session.exec(select(SessionSet.id, SessionExercise.session_id)
                         .join(SessionExercise, SessionExercise.id == SessionSet.session_exercise_id)
                         .where(SessionSet.id.in_([s.id for e in doc.exercises for s in e.sets]))).all()
    if any(sid != session_id for _, sid in taken):
        raise ServiceError("Alcuni id delle serie appartengono a un'altra sessione")

    ws = session.get(WorkoutSession, session_id)
    if ws is not None and doc.rev is not None and doc.rev < ws.rev:
        doc = _keep_done(session_doc(session, session_id), doc)
    was_completed = ws is not None and ws.status == "completed"
    if ws is None:
        ws = WorkoutSession(id=session_id, started_at=_utc(doc.started_at),
                            template_snapshot=snapshot or "")
    ws.template_id, ws.name, ws.notes, ws.rpe, ws.source = doc.template_id, doc.name, doc.notes, doc.rpe, doc.source
    ws.started_at, ws.ended_at, ws.status = _utc(doc.started_at), _utc(doc.ended_at), doc.status
    ws.cur_ex = doc.cur_ex
    ws.rev = (ws.rev or 0) + 1
    ws.updated_at = utcnow()
    session.add(ws)
    session.flush()
    _write_children(session, session_id, doc.exercises)
    session.flush()
    if ws.status == "completed":
        if not ws.ended_at:
            ws.ended_at = utcnow()
        _link_activity(session, ws, doc)
        _fill_heart_rate(session, ws)
    elif was_completed and ws.status == "discarded" and ws.run_id:
        _unlink_activity(session, ws)
    session.commit()
    return session_dict(session, ws.id)


def _keep_done(stored: SessionDoc, doc: SessionDoc) -> SessionDoc:
    """Document written on an old revision: sets already done on the server (by the other device)
    stay done, instead of going back to «to do» with the old copy. For the rest, whoever saves last wins."""
    done = {s.id: s for e in stored.exercises for s in e.sets if s.status == "done"}
    doc = doc.model_copy(deep=True)
    for e in doc.exercises:
        e.sets = [done.get(s.id, s) if s.status == "planned" else s for s in e.sets]
    return doc


def get_session_row(session: Session, session_id: str) -> WorkoutSession:
    ws = session.get(WorkoutSession, session_id)
    if not ws:
        raise NotFound(f"Sessione {session_id} non trovata")
    return ws


def session_doc(session: Session, session_id: str) -> SessionDoc:
    """Full document of a session, to edit it and save it again with put_session."""
    ws = get_session_row(session, session_id)
    exs = session.exec(select(SessionExercise).where(SessionExercise.session_id == session_id)
                       .order_by(SessionExercise.position)).all()
    sets = defaultdict(list)
    if exs:
        for s in session.exec(select(SessionSet).where(SessionSet.session_exercise_id.in_([e.id for e in exs]))
                              .order_by(SessionSet.position)).all():
            sets[s.session_exercise_id].append(s)

    def utc_aware(dt):
        return dt.replace(tzinfo=timezone.utc) if dt else None
    return SessionDoc(
        template_id=ws.template_id, name=ws.name, started_at=utc_aware(ws.started_at), ended_at=utc_aware(ws.ended_at),
        status=ws.status, notes=ws.notes, rpe=ws.rpe, source=ws.source, cur_ex=ws.cur_ex,
        exercises=[ExerciseDoc(exercise_id=e.exercise_id, block_index=e.block_index, block_kind=e.block_kind,
                               block_name=e.block_name or "", rest_s=e.rest_s, notes=e.notes,
                               sets=[SetDoc(id=s.id, started_at=utc_aware(s.started_at),
                                            completed_at=utc_aware(s.completed_at),
                                            **{k: getattr(s, k) for k in SET_FIELDS}) for s in sets[e.id]])
                   for e in exs])


def _volume(sets) -> float:
    return sum((s.reps or 0) * (s.weight_kg or 0) for s in sets if s.status == "done" and s.set_type != "warmup")


def session_dict(session: Session, session_id: str) -> dict:
    ws = get_session_row(session, session_id)
    doc = session_doc(session, session_id)
    names = _names(session, [e.exercise_id for e in doc.exercises])
    exercises = []
    for e in doc.exercises:
        ex = names.get(e.exercise_id)
        d = e.model_dump(mode="json")
        d.update(name=(ex.name_it or ex.name_en) if ex else e.exercise_id,
                 muscles=[m for m in (ex.primary_muscles.split(",") if ex else []) if m],
                 images=len(json.loads(ex.images or "[]")) if ex else 0,
                 volume_kg=round(_volume(e.sets), 1))
        exercises.append(d)
    all_sets = [s for e in doc.exercises for s in e.sets]
    end = ws.ended_at or utcnow()
    return {
        "id": ws.id, "name": ws.name, "template_id": ws.template_id, "status": ws.status, "source": ws.source,
        "started_at": iso(ws.started_at), "ended_at": iso(ws.ended_at),
        "local_start": local(ws.started_at).isoformat(), "duration_s": round((end - ws.started_at).total_seconds()),
        "notes": ws.notes, "rpe": ws.rpe, "run_id": ws.run_id, "cur_ex": ws.cur_ex, "rev": ws.rev,
        "sets_done": sum(s.status == "done" for s in all_sets), "sets_skipped": sum(s.status == "skipped" for s in all_sets),
        "sets_total": len(all_sets), "volume_kg": round(_volume(all_sets), 1), "exercises": exercises,
    }


def list_sessions(session: Session, start: date | None = None, end: date | None = None,
                  limit: int = 50, include_discarded: bool = False) -> list[dict]:
    q = select(WorkoutSession).order_by(WorkoutSession.started_at.desc())
    if not include_discarded:
        q = q.where(WorkoutSession.status != "discarded")
    if start:
        q = q.where(WorkoutSession.started_at >= to_utc_naive(datetime.combine(start, datetime.min.time())))
    if end:
        q = q.where(WorkoutSession.started_at < to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time())))
    out = []
    for ws in session.exec(q.limit(limit)).all():
        d = session_dict(session, ws.id)
        d["exercises"] = [{"name": e["name"], "exercise_id": e["exercise_id"],
                           "sets_done": sum(s["status"] == "done" for s in e["sets"])} for e in d["exercises"]]
        out.append(d)
    return out


def watch_history(session: Session, limit: int = 15) -> list[dict]:
    """Latest completed workouts, in compact form for the watch history (messages to the watch
    have a size limit): only the sets done, the heart rate of the linked activity (at most 100 points,
    [epoch ms, bpm]) and its calories. Same shape as a watch session, to reuse its summary."""
    rows = session.exec(select(WorkoutSession).where(WorkoutSession.status == "completed")
                        .order_by(WorkoutSession.started_at.desc()).limit(limit)).all()
    out = []
    for ws in rows:
        d = session_dict(session, ws.id)
        run = session.get(Run, ws.run_id) if ws.run_id else None
        hr = []
        if run:
            samples = session.exec(select(HrSample).where(HrSample.run_id == run.id, HrSample.ts >= ws.started_at,
                                                          HrSample.ts <= (ws.ended_at or utcnow()))
                                   .order_by(HrSample.ts)).all()
            step = max(1, -(-len(samples) // 100))
            hr = [[int(s.ts.replace(tzinfo=timezone.utc).timestamp() * 1000), s.bpm] for s in samples[::step]]
        exercises = []
        for e in d["exercises"]:
            # n: position of the set in the exercise (in circuits round N is set N of each one)
            sets = [{k: s[k] for k in ("set_type", "reps", "weight_kg", "duration_s") if s.get(k) is not None} | {"status": "done", "n": n}
                    for n, s in enumerate(e["sets"]) if s["status"] == "done"]
            if sets:
                exercises.append({"name": e["name"], "block_index": e["block_index"], "block_kind": e["block_kind"], "sets": sets})
        out.append({"id": ws.id, "name": ws.name, "started_at": d["started_at"], "ended_at": d["ended_at"],
                    "duration_s": round(run.duration_s) if run and run.duration_s else d["duration_s"],
                    "calories": round(run.calories) if run and run.calories else None,
                    "sets_done": d["sets_done"], "volume_kg": d["volume_kg"], "hr": hr, "exercises": exercises})
    return out


def delete_session(session: Session, session_id: str) -> dict:
    ws = get_session_row(session, session_id)
    if ws.run_id:
        _unlink_activity(session, ws)
    session.delete(ws)
    session.commit()
    return {"deleted": session_id}


def restore_session(session: Session, snap: dict) -> dict:
    """Restores a session as it was (snapshot = {"id", "doc", "run_id"})."""
    doc = SessionDoc.model_validate(snap["doc"])
    if ws := session.get(WorkoutSession, snap["id"]):
        if doc.status != "completed" and ws.run_id:
            _unlink_activity(session, ws)
        session.delete(ws)
        session.flush()
    out = put_session(session, snap["id"], doc)
    return out


def session_snapshot(session: Session, session_id: str) -> dict:
    return {"id": session_id, "doc": session_doc(session, session_id).model_dump(mode="json")}


# ---------- targeted edits (used by the assistant tools) ----------

def _edit(session: Session, session_id: str, fn) -> dict:
    doc = session_doc(session, session_id)
    fn(doc)
    return put_session(session, session_id, doc)


def _find_set(doc: SessionDoc, set_id: str) -> tuple[ExerciseDoc, SetDoc]:
    for e in doc.exercises:
        for s in e.sets:
            if s.id == set_id:
                return e, s
    raise NotFound(f"Serie {set_id} non trovata in questa sessione")


def session_of_set(session: Session, set_id: str) -> str:
    row = session.exec(select(SessionExercise.session_id).join(SessionSet, SessionSet.session_exercise_id == SessionExercise.id)
                       .where(SessionSet.id == set_id)).first()
    if not row:
        raise NotFound(f"Serie {set_id} non trovata")
    return row


def update_set(session: Session, set_id: str, changes: dict) -> dict:
    session_id = session_of_set(session, set_id)

    def fn(doc):
        _, s = _find_set(doc, set_id)
        for k, v in changes.items():
            if v is not None and k in SetDoc.model_fields:
                setattr(s, k, v)
        if changes.get("status") == "done":
            s.completed_at = s.completed_at or datetime.now(config.LOCAL_TZ)
            s.reps = s.reps if s.reps is not None else s.target_reps
            s.weight_kg = s.weight_kg if s.weight_kg is not None else s.target_weight_kg
            s.duration_s = s.duration_s if s.duration_s is not None else s.target_duration_s
        SetDoc.model_validate(s.model_dump())               # revalidates the limits
    return _edit(session, session_id, fn)


def add_set(session: Session, session_id: str, exercise_index: int, set_type: str = "normal",
            reps: int | None = None, weight_kg: float | None = None, duration_s: int | None = None) -> dict:
    def fn(doc):
        if not 0 <= exercise_index < len(doc.exercises):
            raise ServiceError(f"Esercizio {exercise_index} non presente nella sessione")
        e = doc.exercises[exercise_index]
        last = e.sets[-1] if e.sets else None
        e.sets.append(SetDoc(id=new_id(), round=last.round if last else 1, set_type=set_type,
                             target_reps=reps if reps is not None else (last.target_reps if last else None),
                             target_weight_kg=weight_kg if weight_kg is not None else (last.target_weight_kg if last else None),
                             target_duration_s=duration_s if duration_s is not None else (last.target_duration_s if last else None),
                             rest_s=last.rest_s if last else e.rest_s))
    return _edit(session, session_id, fn)


def remove_set(session: Session, set_id: str) -> dict:
    session_id = session_of_set(session, set_id)

    def fn(doc):
        e, s = _find_set(doc, set_id)
        e.sets.remove(s)
    return _edit(session, session_id, fn)


def add_exercise(session: Session, session_id: str, exercise_id: str, sets: int = 3, reps: int | None = None,
                 weight_kg: float | None = None, duration_s: int | None = None, set_type: str = "normal",
                 position: int | None = None, rest_s: int | None = 90) -> dict:
    def fn(doc):
        block = (max((e.block_index for e in doc.exercises), default=-1) + 1)
        e = ExerciseDoc(exercise_id=exercise_id, block_index=block, rest_s=rest_s, sets=[
            SetDoc(id=new_id(), set_type=set_type, target_reps=reps, target_weight_kg=weight_kg,
                   target_duration_s=duration_s, rest_s=rest_s) for _ in range(sets)])
        if position is None or position >= len(doc.exercises):
            doc.exercises.append(e)
        else:
            doc.exercises.insert(max(0, position), e)
    return _edit(session, session_id, fn)


def remove_exercise(session: Session, session_id: str, exercise_index: int) -> dict:
    def fn(doc):
        if not 0 <= exercise_index < len(doc.exercises):
            raise ServiceError(f"Esercizio {exercise_index} non presente nella sessione")
        doc.exercises.pop(exercise_index)
    return _edit(session, session_id, fn)


def finish_session(session: Session, session_id: str, notes: str | None = None, rpe: float | None = None) -> dict:
    def fn(doc):
        if doc.status != "in_progress":
            raise ServiceError("La sessione non è in corso")
        doc.status = "completed"
        doc.ended_at = datetime.now(config.LOCAL_TZ)
        if notes is not None:
            doc.notes = notes
        if rpe is not None:
            doc.rpe = rpe
    out = _edit(session, session_id, fn)
    out["records"] = session_records(session, session_id)
    return out


def discard_session(session: Session, session_id: str) -> dict:
    def fn(doc):
        doc.status = "discarded"
        doc.ended_at = doc.ended_at or datetime.now(config.LOCAL_TZ)
    return _edit(session, session_id, fn)


def template_from_session(session: Session, session_id: str, template_id: int | None = None,
                          name: str | None = None) -> dict:
    """Updates a blueprint (or creates a new one) with the session structure: exercises, sets, reps, weights.

    Allowed even with the session in progress (workout mode «Salva programma» button): it is the only
    blueprint change allowed during a workout, because it starts from that very workout."""
    doc = session_doc(session, session_id)
    if doc.status == "discarded":
        raise Conflict("L'allenamento è stato scartato")
    blocks, by_block = [], defaultdict(list)
    for e in doc.exercises:
        by_block[e.block_index].append(e)
    for bi in sorted(by_block):
        exs = by_block[bi]
        kind = exs[0].block_kind
        # circuit («superset» included): alternating exercises, one set each; each set is a round, so they are all
        # kept and the program has a single round. Other round-based blocks keep the sets of the first round.
        circuit = kind in ("superset", "circuit")
        kind = "circuit" if circuit else kind
        rounds = 1 if circuit or kind == "straight" else max((s.round for e in exs for s in e.sets), default=1)
        tex = []
        for e in exs:
            # all the sets of the first round, even those not done today: the structure does not depend on what was skipped
            per_round = e.sets if circuit else [s for s in e.sets if s.round == 1] or e.sets[:1]
            if not per_round:
                continue
            tex.append({"exercise_id": e.exercise_id, "notes": e.notes, "rest_s": e.rest_s, "sets": [
                {"type": s.set_type, "reps": s.reps if s.reps is not None else s.target_reps,
                 "reps_max": s.target_reps_max, "weight_kg": s.weight_kg if s.weight_kg is not None else s.target_weight_kg,
                 "duration_s": s.duration_s if s.duration_s is not None else s.target_duration_s,
                 "distance_m": s.distance_m if s.distance_m is not None else s.target_distance_m,
                 "rest_s": s.rest_s} for s in per_round]})
        if tex:
            blocks.append({"kind": kind, "rounds": rounds, "name": exs[0].block_name or "", "exercises": tex})
    data = TemplateIn(name=name or doc.name, notes="", blocks=blocks)
    from_active = doc.status == "in_progress"
    if template_id:
        t = get_template(session, template_id)
        data.notes = t.notes
        if not name:
            data.name = t.name
        out = update_template(session, template_id, data, from_active=from_active)
    else:
        out = create_template(session, data, from_active=from_active)
    # the session now starts from the saved blueprint: from here on «changes» are counted against it
    ws = get_session_row(session, session_id)
    t = get_template(session, out["id"])
    ws.template_id, ws.template_snapshot = t.id, t.data
    session.add(ws)
    session.commit()
    return out


# ---------- link with activities ----------

LINKABLE = ("other", "strength", "workout")    # «Altro allenamento», weight training, gym
MIN_OVERLAP = 0.8


def _overlap_ok(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> float | None:
    """Overlap in seconds if it covers at least 80% of the longer of the two intervals (so it works whether the
    gym starts before the watch workout or vice versa), otherwise None."""
    overlap = (min(a1, b1) - max(a0, b0)).total_seconds()
    longest = max((a1 - a0).total_seconds(), (b1 - b0).total_seconds(), 1)
    return overlap if overlap > 0 and overlap / longest >= MIN_OVERLAP else None


def _sources(session: Session, run_id: int) -> set[str]:
    from ..models import RunSource
    return set(session.exec(select(RunSource.source).where(RunSource.run_id == run_id)).all())


def _has_watch_data(doc: SessionDoc | None) -> bool:
    return bool(doc and (doc.hr or doc.calories is not None or doc.active_s is not None))


def _ms(t: int) -> datetime:
    return datetime.fromtimestamp(t / 1000, timezone.utc)


def _gym_run_in(ws: WorkoutSession, doc: SessionDoc | None, end: datetime):
    """The activity created by the gym, with heart rate, calories and active duration from the watch if available."""
    from ..ingest import HrIn, RunIn
    hr = [HrIn(t=_ms(t), bpm=b) for t, b in (doc.hr if doc else [])]
    active = doc.active_s if doc and doc.active_s else None
    return RunIn(external_id=f"gym:{ws.id}", source="gym", start_time=ws.started_at.replace(tzinfo=timezone.utc),
                 end_time=end.replace(tzinfo=timezone.utc), exercise_type="workout", title=ws.name,
                 duration_s=active or (end - ws.started_at).total_seconds(),
                 calories=doc.calories if doc else None, hr=hr)


def _has_hr(session: Session, run_id: int) -> bool:
    return session.exec(select(HrSample.id).where(HrSample.run_id == run_id).limit(1)).first() is not None


def _fill_watch_data(session: Session, run: Run, doc: SessionDoc | None):
    """Activity from another source (Samsung): watch heart rate and calories only where missing."""
    if not _has_watch_data(doc):
        return
    from ..ingest import recompute
    if doc.hr and not _has_hr(session, run.id):
        session.add_all([HrSample(run_id=run.id, ts=_ms(t).replace(tzinfo=None), bpm=b) for t, b in doc.hr])
        session.flush()
    if doc.calories is not None and run.calories is None:
        run.calories = doc.calories
    recompute(session, run)
    session.add(run)


def _as_workout(run: Run, ws: WorkoutSession):
    if not run.title:
        run.title = ws.name
    run.exercise_type = "workout"                 # in Activities it always shows as Gym


def _link_activity(session: Session, ws: WorkoutSession, doc: SessionDoc | None = None):
    """The completed session becomes an activity: the watch one overlapping for at least 80% of the longer
    of the two ("other workout", weights), or a new one with the data of the watch Gym app."""
    from ..ingest import upsert_run
    end = ws.ended_at or utcnow()
    current = session.get(Run, ws.run_id) if ws.run_id else None
    if current:
        if not _has_watch_data(doc):
            return
        if _sources(session, current.id) <= {"gym"}:
            upsert_run(session, _gym_run_in(ws, doc, end))          # same source: updates heart rate and calories
        else:
            _fill_watch_data(session, current, doc)
        return
    taken = set(session.exec(select(WorkoutSession.run_id).where(WorkoutSession.run_id != None,  # noqa: E711
                                                                 WorkoutSession.id != ws.id)).all())
    best, best_overlap = None, 0.0
    for r in session.exec(select(Run).where(Run.start_time < end, Run.end_time > ws.started_at,
                                            Run.exercise_type.in_(LINKABLE))).all():
        if r.id in taken:
            continue
        overlap = _overlap_ok(ws.started_at, end, r.start_time, r.end_time)
        if overlap and overlap > best_overlap:
            best, best_overlap = r, overlap
    if best is None:
        best, _ = upsert_run(session, _gym_run_in(ws, doc, end))
    else:
        _as_workout(best, ws)
        session.add(best)
        _fill_watch_data(session, best, doc)
    ws.run_id = best.id
    session.add(ws)


def _unlink_activity(session: Session, ws: WorkoutSession):
    """Removes the link; the activity created by the gym (without other sources) is deleted."""
    from ..models import RunSource
    run = session.get(Run, ws.run_id) if ws.run_id else None
    ws.run_id = None
    session.add(ws)
    if run:
        sources = set(session.exec(select(RunSource.source).where(RunSource.run_id == run.id)).all())
        if sources <= {"gym"}:
            session.delete(run)
    session.flush()


def _fill_heart_rate(session: Session, ws: WorkoutSession):
    """Average and max HR of each set from the samples of the linked activity (if HR is not already there)."""
    if not ws.run_id:
        return
    hr = session.exec(select(HrSample).where(HrSample.run_id == ws.run_id).order_by(HrSample.ts)).all()
    if not hr:
        return
    exs = session.exec(select(SessionExercise.id).where(SessionExercise.session_id == ws.id)).all()
    sets = session.exec(select(SessionSet).where(SessionSet.session_exercise_id.in_(exs), SessionSet.status == "done",
                                                 SessionSet.completed_at != None)).all()  # noqa: E711
    for s in sets:
        if s.hr_avg is not None:
            continue
        a = s.started_at or s.completed_at - timedelta(seconds=s.duration_s or 45)
        vals = [h.bpm for h in hr if a <= h.ts <= s.completed_at]
        if vals:
            s.hr_avg, s.hr_max = round(sum(vals) / len(vals), 1), max(vals)
            session.add(s)


def relink_new_runs(session: Session, runs: list[Run]):
    """Newly arrived activities (e.g. the «altro allenamento» recorded by Samsung Health) that overlap for
    at least 80% a gym session already linked to an activity created by the gym: the session moves
    to the watch activity and the gym one is deleted. Gym app heart rate and calories move
    to the new activity if missing there."""
    from ..ingest import recompute
    for run in runs:
        if run.exercise_type not in LINKABLE:
            continue
        for ws in session.exec(select(WorkoutSession).where(WorkoutSession.status == "completed",
                                                            WorkoutSession.run_id != None,  # noqa: E711
                                                            WorkoutSession.started_at < run.end_time,
                                                            WorkoutSession.ended_at > run.start_time)).all():
            old = session.get(Run, ws.run_id)
            if old is None or old.id == run.id:
                continue
            if _sources(session, old.id) != {"gym"}:
                continue                          # already linked to a real activity
            if not _overlap_ok(ws.started_at, ws.ended_at, run.start_time, run.end_time):
                continue
            ws.run_id = run.id
            _as_workout(run, ws)
            if not _has_hr(session, run.id):
                for h in session.exec(select(HrSample).where(HrSample.run_id == old.id)).all():
                    h.run_id = run.id             # the Gym app heart rate goes to the watch activity
                    session.add(h)
            if run.calories is None:
                run.calories = old.calories
            session.add_all([ws, run])
            session.flush()
            recompute(session, run)
            session.delete(old)
            session.flush()
            _fill_heart_rate(session, ws)
            break


def promote_linked_runs(session: Session) -> int:
    """Activities linked to a gym session ("other", weights): they become "workout".
    Needed for those linked before this rule; at startup, idempotent."""
    rows = session.exec(select(Run).join(WorkoutSession, WorkoutSession.run_id == Run.id)
                        .where(Run.exercise_type.in_(("other", "strength")))).all()
    for r in rows:
        r.exercise_type = "workout"
        session.add(r)
    session.commit()
    return len(rows)


def session_for_run(session: Session, run_id: int) -> dict | None:
    ws = session.exec(select(WorkoutSession).where(WorkoutSession.run_id == run_id)).first()
    return session_dict(session, ws.id) if ws else None


# ---------- progress ----------

def e1rm(weight: float | None, reps: int | None) -> float | None:
    """Estimated 1RM (Epley)."""
    if not weight or not reps:
        return None
    return round(weight if reps == 1 else weight * (1 + reps / 30), 1)


def _done_sets(session: Session, exercise_id: str | None = None, since: datetime | None = None):
    q = (select(SessionSet, SessionExercise.exercise_id, WorkoutSession)
         .join(SessionExercise, SessionExercise.id == SessionSet.session_exercise_id)
         .join(WorkoutSession, WorkoutSession.id == SessionExercise.session_id)
         .where(SessionSet.status == "done", WorkoutSession.status == "completed")
         .order_by(WorkoutSession.started_at))
    if exercise_id:
        q = q.where(SessionExercise.exercise_id == exercise_id)
    if since:
        q = q.where(WorkoutSession.started_at >= since)
    return session.exec(q).all()


def exercise_history(session: Session, exercise_id: str, limit: int = 30) -> dict:
    ex = session.get(Exercise, exercise_id)
    if not ex:
        raise NotFound(f"Esercizio '{exercise_id}' non trovato")
    by_session: dict[str, dict] = {}
    for s, _, ws in _done_sets(session, exercise_id):
        d = by_session.setdefault(ws.id, {"session_id": ws.id, "date": local(ws.started_at).date().isoformat(),
                                          "sets": [], "best_e1rm": None, "volume_kg": 0.0, "best_set": None})
        d["sets"].append({"reps": s.reps, "weight_kg": s.weight_kg, "duration_s": s.duration_s, "type": s.set_type})
        if s.set_type != "warmup":
            d["volume_kg"] = round(d["volume_kg"] + (s.reps or 0) * (s.weight_kg or 0), 1)
            est = e1rm(s.weight_kg, s.reps)
            if est and (d["best_e1rm"] is None or est > d["best_e1rm"]):
                d["best_e1rm"], d["best_set"] = est, f"{s.reps} × {s.weight_kg:g} kg"
    rows = list(by_session.values())
    best = max((r for r in rows if r["best_e1rm"]), key=lambda r: r["best_e1rm"], default=None)
    return {"exercise": exercise_dict(ex), "sessions": rows[-limit:],
            "best": {"e1rm": best["best_e1rm"], "set": best["best_set"], "date": best["date"]} if best else None,
            "last": rows[-1] if rows else None, "records": exercise_records(session, exercise_id)}


def last_performance(session: Session, exercise_ids: list[str]) -> dict[str, str]:
    """For each exercise, what you did last time (e.g. "8 × 60 kg")."""
    out = {}
    for ex_id in set(exercise_ids):
        rows = _done_sets(session, ex_id)
        if not rows:
            continue
        last_session = rows[-1][2].id
        sets = [s for s, _, ws in rows if ws.id == last_session and s.set_type != "warmup"] or [rows[-1][0]]
        top = max(sets, key=lambda s: (s.weight_kg or 0, s.reps or 0))
        if top.weight_kg:
            out[ex_id] = f"{top.reps or '?'} × {top.weight_kg:g} kg"
        elif top.reps:
            out[ex_id] = f"{top.reps} ripetizioni"
        elif top.duration_s:
            out[ex_id] = f"{top.duration_s} s"
    return out


# ---------- personal records ----------
# As in gym apps (Strong, Hevy): every working set (warm-ups excluded) is compared with all the sets of the same
# exercise done before it. Kinds, in order of importance:
#   weight   heaviest weight ever, with any reps
#   reps     more reps than ever at that weight or more (same weight, one more rep, is a record);
#            for exercises without weight (pull-ups, push-ups), most reps in a set
#   e1rm     best estimated 1RM (Epley)
#   volume   best set volume (weight x reps)
#   duration longest set, for timed exercises (plank)
# The first time an exercise is done there is nothing to beat: no records.
REC_KINDS = ("weight", "reps", "e1rm", "volume", "duration")
REC_LABELS = {"weight": "peso massimo", "reps": "più ripetizioni", "e1rm": "1RM stimato", "volume": "volume della serie",
              "duration": "durata"}


def _new_bests() -> dict:
    return {"weight": 0.0, "e1rm": 0.0, "volume": 0.0, "reps_bw": 0, "duration": 0, "front": {}, "n": 0}


def _set_label(reps, weight, duration) -> str:
    if weight and reps:
        return f"{reps} × {weight:g} kg"
    if reps:
        return f"{reps} ripetizioni"
    return f"{duration} s" if duration else ""


def _record_kinds(b: dict, reps, weight, duration) -> list[str]:
    """Which records the set beats, compared with the bests so far (b)."""
    out = []
    # only against sets of the same kind: the first squat with a barbell after bodyweight ones beats nothing
    if weight and reps:
        if not b["weight"]:
            return []
        if weight > b["weight"]:
            out.append("weight")
        elif reps > max((r for w, r in b["front"].items() if w >= weight), default=0):
            out.append("reps")
        est = e1rm(weight, reps)
        if est > b["e1rm"]:
            out.append("e1rm")
        if weight * reps > b["volume"]:
            out.append("volume")
    elif reps and not weight:
        if b["reps_bw"] and reps > b["reps_bw"]:
            out.append("reps")
    elif duration and b["duration"] and duration > b["duration"]:
        out.append("duration")
    return out


def _add_best(b: dict, reps, weight, duration) -> None:
    b["n"] += 1
    if weight and reps:
        b["weight"] = max(b["weight"], weight)
        b["e1rm"] = max(b["e1rm"], e1rm(weight, reps))
        b["volume"] = max(b["volume"], weight * reps)
        b["front"][weight] = max(b["front"].get(weight, 0), reps)
    elif reps:
        b["reps_bw"] = max(b["reps_bw"], reps)
    if duration:
        b["duration"] = max(b["duration"], duration)


def _working(s: SessionSet) -> bool:
    return s.set_type != "warmup" and bool(s.reps or s.duration_s)


def bests_before(session: Session, before: datetime | None = None) -> dict[str, dict]:
    """The bests of every exercise in the completed workouts started before `before`: workout mode uses them to
    spot a record as soon as a set is done, also for exercises added during the workout (same rules as
    _record_kinds, in workout.js)."""
    out: dict[str, dict] = {}
    for s, ex_id, ws in _done_sets(session):
        if _working(s) and (before is None or ws.started_at < before):
            _add_best(out.setdefault(ex_id, _new_bests()), s.reps, s.weight_kg, s.duration_s)
    return {k: {**v, "front": [[w, r] for w, r in sorted(v["front"].items())]} for k, v in out.items()}


def session_records(session: Session, session_id: str) -> list[dict]:
    """Records beaten in this workout, one entry per exercise: the kinds beaten, the set that beat the most
    important one, and the previous best for that kind."""
    ws = get_session_row(session, session_id)
    rows = [r for r in _done_sets(session) if r[2].id == session_id or r[2].started_at < ws.started_at]
    rows.sort(key=lambda r: (r[2].id == session_id, r[2].started_at, r[0].completed_at or r[2].started_at, r[0].position))
    bests: dict[str, dict] = {}
    start: dict[str, dict] = {}
    found: dict[str, dict] = {}
    for s, ex_id, w in rows:
        if not _working(s):
            continue
        b = bests.setdefault(ex_id, _new_bests())
        if w.id == session_id:
            # "previous" is the best before this workout, not an earlier set of the same day
            p0 = start.setdefault(ex_id, {**b, "front": dict(b["front"])})
            # a record beats the workouts before and the earlier sets of the day
            before = _record_kinds(p0, s.reps, s.weight_kg, s.duration_s)
            kinds = [k for k in _record_kinds(b, s.reps, s.weight_kg, s.duration_s) if k in before]
            if kinds:
                prev = {"weight": p0["weight"], "e1rm": p0["e1rm"], "volume": p0["volume"], "duration": p0["duration"],
                        "reps": p0["reps_bw"] if not s.weight_kg else
                        max((r for wt, r in p0["front"].items() if wt >= s.weight_kg), default=0)}
                f = found.setdefault(ex_id, {"kinds": set(), "sets": [], "top": None})
                f["kinds"].update(kinds)
                f["sets"].append({"set_id": s.id, "kinds": kinds})
                rank = min(REC_KINDS.index(k) for k in kinds)
                if f["top"] is None or rank <= f["top"][0]:
                    f["top"] = (rank, s, prev[REC_KINDS[rank]])
        _add_best(b, s.reps, s.weight_kg, s.duration_s)
    names = _names(session, found)
    out = []
    for ex_id, f in found.items():
        rank, s, prev = f["top"]
        kinds = [k for k in REC_KINDS if k in f["kinds"]]
        main = REC_KINDS[rank]
        prev_txt = (f"{prev:g} kg" if main in ("weight", "e1rm", "volume") else f"{prev} s" if main == "duration"
                    else f"{prev} rip." if prev else "")
        out.append({"exercise_id": ex_id, "name": (names[ex_id].name_it or names[ex_id].name_en) if ex_id in names else ex_id,
                    "set": _set_label(s.reps, s.weight_kg, s.duration_s), "kind": main, "kinds": kinds,
                    "labels": [REC_LABELS[k] for k in kinds], "previous": prev, "previous_text": prev_txt,
                    "e1rm": e1rm(s.weight_kg, s.reps), "sets": f["sets"]})
    return out


def exercise_records(session: Session, exercise_id: str) -> dict:
    """The exercise's records (with the set and the day), the best weight for each number of reps, and the days
    the heaviest weight went up."""
    best: dict[str, dict] = {}
    rep_max: dict[int, dict] = {}
    weight_steps: list[dict] = []
    b = _new_bests()
    for s, _, ws in _done_sets(session, exercise_id):
        if not _working(s):
            continue
        day = local(ws.started_at).date().isoformat()
        label = _set_label(s.reps, s.weight_kg, s.duration_s)
        vals = {"weight": s.weight_kg if s.reps else None, "e1rm": e1rm(s.weight_kg, s.reps),
                "volume": (s.weight_kg * s.reps) if s.weight_kg and s.reps else None,
                "reps": s.reps if s.reps and not s.weight_kg else None, "duration": s.duration_s}
        for k, v in vals.items():
            if v and (k not in best or v > best[k]["value"]):
                best[k] = {"value": round(v, 1) if isinstance(v, float) else v, "set": label, "date": day,
                           "session_id": ws.id, "label": REC_LABELS[k]}
        if s.weight_kg and s.reps:
            if s.weight_kg > b["weight"]:
                weight_steps.append({"date": day, "weight_kg": s.weight_kg, "set": label, "session_id": ws.id,
                                     "previous": b["weight"] or None})
            if s.reps <= 20 and (s.reps not in rep_max or s.weight_kg > rep_max[s.reps]["weight_kg"]):
                rep_max[s.reps] = {"reps": s.reps, "weight_kg": s.weight_kg, "date": day, "session_id": ws.id}
        _add_best(b, s.reps, s.weight_kg, s.duration_s)
    # keep only the days the weight went up compared with the previous day shown (several sets of the same day: the last)
    steps: list[dict] = []
    for st in weight_steps:
        if steps and steps[-1]["date"] == st["date"]:
            st = {**st, "previous": steps[-1]["previous"]}
            steps[-1] = st
        else:
            steps.append(st)
    return {"best": [best[k] | {"kind": k} for k in REC_KINDS if k in best],
            "rep_maxes": [rep_max[r] for r in sorted(rep_max)],
            "weight_steps": steps[::-1]}


def progress(session: Session, days: int = 30) -> dict:
    """Summary: sessions, weekly volume, sets per muscle (7 and 30 days), recent records."""
    now = utcnow()
    since = now - timedelta(days=max(days, 84))
    rows = _done_sets(session, since=since)
    names = _names(session, {ex for _, ex, _ in rows})
    weekly = defaultdict(lambda: {"volume_kg": 0.0, "sessions": set(), "sets": 0})
    muscles = {7: defaultdict(int), 30: defaultdict(int)}
    for s, ex_id, ws in rows:
        if s.set_type == "warmup":
            continue
        d = local(ws.started_at).date()
        wk = (d - timedelta(days=d.weekday())).isoformat()
        weekly[wk]["volume_kg"] += (s.reps or 0) * (s.weight_kg or 0)
        weekly[wk]["sessions"].add(ws.id)
        weekly[wk]["sets"] += 1
        ex = names.get(ex_id)
        for span in (7, 30):
            if ws.started_at >= now - timedelta(days=span) and ex:
                for m in [m for m in ex.primary_muscles.split(",") if m]:
                    muscles[span][m] += 1
    sessions = session.exec(select(WorkoutSession).where(WorkoutSession.status == "completed",
                                                         WorkoutSession.started_at >= now - timedelta(days=days))).all()
    recent = session.exec(select(WorkoutSession).where(WorkoutSession.status == "completed")
                          .order_by(WorkoutSession.started_at.desc()).limit(8)).all()
    records = []
    for ws in recent:
        for r in session_records(session, ws.id):
            records.append({**r, "date": local(ws.started_at).date().isoformat()})
    return {
        "days": days, "sessions": len(sessions),
        "weekly": [{"week": k, "volume_kg": round(v["volume_kg"], 1), "sessions": len(v["sessions"]), "sets": v["sets"]}
                   for k, v in sorted(weekly.items())][-12:],
        "muscles_7": [{"muscle": m, "muscle_it": MUSCLES_IT.get(m, m), "sets": n}
                      for m, n in sorted(muscles[7].items(), key=lambda x: -x[1])],
        "muscles_30": [{"muscle": m, "muscle_it": MUSCLES_IT.get(m, m), "sets": n}
                       for m, n in sorted(muscles[30].items(), key=lambda x: -x[1])],
        "records": records[:10],
        "active": session_dict(session, a.id) if (a := active_session(session)) else None,
    }


# ---------- measurements ----------

MEASUREMENTS = {
    "weight": ("Peso", "kg"), "body_fat": ("Grasso corporeo", "%"), "neck": ("Collo", "cm"), "shoulders": ("Spalle", "cm"),
    "chest": ("Petto", "cm"), "waist": ("Vita", "cm"), "hips": ("Fianchi", "cm"), "arm_r": ("Braccio destro", "cm"),
    "arm_l": ("Braccio sinistro", "cm"), "forearm": ("Avambraccio", "cm"), "thigh_r": ("Coscia destra", "cm"),
    "thigh_l": ("Coscia sinistra", "cm"), "calf": ("Polpaccio", "cm"),
}


def measurement_dict(m: BodyMeasurement) -> dict:
    label, _ = MEASUREMENTS.get(m.kind, (m.kind, m.unit))
    return {"id": m.id, "ts": iso(m.ts), "local_time": local(m.ts).isoformat(), "kind": m.kind, "label": label,
            "value": m.value, "unit": m.unit, "notes": m.notes}


def list_measurements(session: Session, kind: str | None = None, limit: int = 300) -> list[dict]:
    q = select(BodyMeasurement).order_by(BodyMeasurement.ts.desc())
    if kind:
        q = q.where(BodyMeasurement.kind == kind)
    return [measurement_dict(m) for m in session.exec(q.limit(limit)).all()]


def add_measurement(session: Session, kind: str, value: float, ts: datetime | None = None, notes: str = "",
                    unit: str | None = None) -> dict:
    if kind not in MEASUREMENTS:
        raise ServiceError(f"Misura sconosciuta: {kind}. Possibili: {', '.join(MEASUREMENTS)}")
    if not 0 < value < 1000:
        raise ServiceError("Valore fuori scala")
    m = BodyMeasurement(ts=_utc(ts) if ts else utcnow(), kind=kind, value=value,
                        unit=unit or MEASUREMENTS[kind][1], notes=notes[:500])
    session.add(m)
    session.commit()
    session.refresh(m)
    return measurement_dict(m)


def get_measurement(session: Session, mid: int) -> BodyMeasurement:
    m = session.get(BodyMeasurement, mid)
    if not m:
        raise NotFound(f"Misura {mid} non trovata")
    return m


def update_measurement(session: Session, mid: int, value: float | None = None, ts: datetime | None = None,
                       notes: str | None = None) -> dict:
    m = get_measurement(session, mid)
    if value is not None:
        if not 0 < value < 1000:
            raise ServiceError("Valore fuori scala")
        m.value = value
    if ts is not None:
        m.ts = _utc(ts)
    if notes is not None:
        m.notes = notes[:500]
    session.add(m)
    session.commit()
    return measurement_dict(m)


def delete_measurement(session: Session, mid: int) -> dict:
    session.delete(get_measurement(session, mid))
    session.commit()
    return {"deleted": mid}


def restore_measurement(session: Session, snap: dict) -> dict:
    if m := session.get(BodyMeasurement, snap["id"]):
        session.delete(m)
        session.flush()
    m = BodyMeasurement.model_validate(snap)
    session.add(m)
    session.commit()
    return measurement_dict(m)


# ---------- progress photos and videos ----------

MEDIA_DIR = "media/progress"
MAX_PHOTO = 20 * 1024 * 1024
MAX_VIDEO = 300 * 1024 * 1024
MIME_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic",
            "video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm"}


def media_dict(m: ProgressMedia) -> dict:
    return {"id": m.id, "ts": iso(m.ts), "local_time": local(m.ts).isoformat(), "kind": m.kind, "mime": m.mime,
            "size": m.size, "tag": m.tag, "notes": m.notes, "session_id": m.session_id}


def save_media(session: Session, stream, mime: str, tag: str = "", notes: str = "", ts: datetime | None = None,
               session_id: str | None = None) -> dict:
    mime = (mime or "").split(";")[0].lower()
    if mime not in MIME_EXT:
        raise ServiceError("Formato non supportato: servono foto (JPEG, PNG, WebP, HEIC) o video (MP4, MOV, WebM)")
    kind = "video" if mime.startswith("video/") else "photo"
    limit = MAX_VIDEO if kind == "video" else MAX_PHOTO
    folder = config.DATA_DIR / MEDIA_DIR
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{MIME_EXT[mime]}"
    path, size = folder / name, 0
    try:
        with path.open("wb") as f:
            while chunk := stream.read(1 << 20):
                size += len(chunk)
                if size > limit:
                    raise ServiceError(f"File troppo grande (massimo {limit // (1024 * 1024)} MB)")
                f.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if not size:
        path.unlink(missing_ok=True)
        raise ServiceError("File vuoto")
    m = ProgressMedia(ts=_utc(ts) if ts else utcnow(), kind=kind, path=name, mime=mime, size=size,
                      tag=tag[:20], notes=notes[:500], session_id=session_id)
    session.add(m)
    session.commit()
    session.refresh(m)
    return media_dict(m)


def list_media(session: Session, limit: int = 200) -> list[dict]:
    return [media_dict(m) for m in session.exec(select(ProgressMedia).order_by(ProgressMedia.ts.desc()).limit(limit)).all()]


def media_file(session: Session, media_id: int):
    m = session.get(ProgressMedia, media_id)
    if not m:
        raise NotFound("Media non trovato")
    path = config.DATA_DIR / MEDIA_DIR / m.path
    if not path.exists():
        raise NotFound("File non trovato sul disco")
    return path, m.mime


def delete_media(session: Session, media_id: int) -> dict:
    m = session.get(ProgressMedia, media_id)
    if not m:
        raise NotFound("Media non trovato")
    (config.DATA_DIR / MEDIA_DIR / m.path).unlink(missing_ok=True)
    session.delete(m)
    session.commit()
    return {"deleted": media_id}
