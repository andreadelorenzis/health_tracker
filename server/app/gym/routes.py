import json
from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..db import get_session
from ..deps import require_dashboard
from . import exercises, service
from .schema import SessionDoc, TemplateIn

router = APIRouter(prefix="/api/gym")
auth = [Depends(require_dashboard)]


# ---------- exercises ----------

@router.get("/exercises")
def search(q: str = "", muscle: str = "", equipment: str = "", category: str = "",
           limit: int = Query(50, ge=1, le=1000), session: Session = Depends(get_session)):
    return {"exercises": exercises.search_exercises(session, q, muscle, equipment, category, limit),
            "muscles": exercises.MUSCLES_IT, "equipment": exercises.EQUIPMENT_IT}


@router.get("/exercises/{exercise_id}")
def exercise(exercise_id: str, session: Session = Depends(get_session)):
    e = exercises.get_exercise(session, exercise_id)
    return {**exercises.exercise_dict(e, full=True), "history": service.exercise_history(session, exercise_id)}


@router.get("/exercises/{exercise_id}/image/{n}")
def exercise_image(exercise_id: str, n: int, session: Session = Depends(get_session)):
    return FileResponse(exercises.image_path(session, exercise_id, n), headers={"Cache-Control": "max-age=604800"})


@router.post("/exercises", dependencies=auth)
def create_exercise(payload: exercises.CustomExerciseIn, session: Session = Depends(get_session)):
    return exercises.create_custom(session, payload)


class ExercisePatch(BaseModel):
    name_it: str | None = Field(None, max_length=120)
    aliases: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=1000)
    video_url: str | None = Field(None, max_length=500)


@router.patch("/exercises/{exercise_id}", dependencies=auth)
def patch_exercise(exercise_id: str, payload: ExercisePatch, session: Session = Depends(get_session)):
    return exercises.update_exercise(session, exercise_id, payload.model_dump(exclude_none=True))


@router.delete("/exercises/{exercise_id}", dependencies=auth)
def delete_exercise(exercise_id: str, session: Session = Depends(get_session)):
    return exercises.delete_custom(session, exercise_id)


# ---------- blueprints ----------

@router.get("/templates")
def templates(archived: bool = False, session: Session = Depends(get_session)):
    return {"templates": service.list_templates(session, archived)}


@router.get("/templates/{template_id}")
def template(template_id: int, session: Session = Depends(get_session)):
    return service.template_dict(session, service.get_template(session, template_id))


@router.post("/templates", dependencies=auth)
def create_template(payload: TemplateIn, session: Session = Depends(get_session)):
    return service.create_template(session, payload)


@router.put("/templates/{template_id}", dependencies=auth)
def update_template(template_id: int, payload: TemplateIn, session: Session = Depends(get_session)):
    return service.update_template(session, template_id, payload)


@router.post("/templates/{template_id}/duplicate", dependencies=auth)
def duplicate(template_id: int, session: Session = Depends(get_session)):
    return service.duplicate_template(session, template_id)


@router.post("/templates/{template_id}/archive", dependencies=auth)
def archive(template_id: int, archived: bool = True, session: Session = Depends(get_session)):
    return service.set_archived(session, template_id, archived)


@router.delete("/templates/{template_id}", dependencies=auth)
def delete_template(template_id: int, session: Session = Depends(get_session)):
    return service.delete_template(session, template_id)


# ---------- sessions ----------

class StartIn(BaseModel):
    template_id: int | None = None
    name: str | None = Field(None, max_length=120)
    id: str | None = None                      # UUID chosen by the client (optional)


@router.post("/sessions", dependencies=auth)
def start(payload: StartIn, session: Session = Depends(get_session)):
    return service.start_session(session, payload.template_id, payload.name, payload.id)


@router.get("/sessions")
def sessions(start: date | None = None, end: date | None = None, limit: int = Query(50, ge=1, le=500),
             session: Session = Depends(get_session)):
    return {"sessions": service.list_sessions(session, start, end, limit)}


@router.get("/sessions/active")
def active(session: Session = Depends(get_session)):
    a = service.active_session(session)
    if not a:
        return {"session": None}
    d = service.session_dict(session, a.id)
    d["last"] = service.last_performance(session, [e["exercise_id"] for e in d["exercises"]])
    # the bests before this workout: workout mode announces a record as soon as a set beats them
    d["bests"] = service.bests_before(session, a.started_at)
    # the blocks of the starting workout: workout mode reads their durations (EMOM/AMRAP) and intervals
    d["template_blocks"] = json.loads(a.template_snapshot or "{}").get("blocks", [])
    return {"session": d}


@router.get("/sessions/history")
def history(limit: int = Query(15, ge=1, le=50), session: Session = Depends(get_session)):
    """Compact history for the watch (via HealthSync): latest completed workouts with sets done and heart rate."""
    return {"sessions": service.watch_history(session, limit)}


@router.get("/sessions/active/rev")
def active_rev(session: Session = Depends(get_session)):
    """Only id and revision of the workout in progress: dashboard and watch ask for it every few seconds and
    download the whole session only if it changed."""
    a = service.active_session(session)
    return {"id": a.id, "rev": a.rev} if a else {"id": None, "rev": None}


@router.get("/sessions/{session_id}")
def get_session_detail(session_id: str, session: Session = Depends(get_session)):
    d = service.session_dict(session, session_id)
    d["last"] = service.last_performance(session, [e["exercise_id"] for e in d["exercises"]])
    if d["status"] == "completed":
        d["records"] = service.session_records(session, session_id)
    else:
        ws = service.get_session_row(session, session_id)
        d["bests"] = service.bests_before(session, ws.started_at)
    return d


@router.put("/sessions/{session_id}", dependencies=auth)
def put(session_id: str, payload: SessionDoc, session: Session = Depends(get_session)):
    """Saves the whole session (idempotent): used by workout mode and by app sync."""
    out = service.put_session(session, session_id, payload)
    if out["status"] == "completed":
        out["records"] = service.session_records(session, session_id)
    return out


@router.delete("/sessions/{session_id}", dependencies=auth)
def delete_session(session_id: str, session: Session = Depends(get_session)):
    return service.delete_session(session, session_id)


class ToTemplateIn(BaseModel):
    template_id: int | None = None             # updates this blueprint; empty = creates a new blueprint
    name: str | None = Field(None, max_length=120)


@router.post("/sessions/{session_id}/to-template", dependencies=auth)
def to_template(session_id: str, payload: ToTemplateIn, session: Session = Depends(get_session)):
    return service.template_from_session(session, session_id, payload.template_id, payload.name)


@router.get("/progress")
def progress(days: int = Query(30, ge=7, le=365), session: Session = Depends(get_session)):
    return service.progress(session, days)


# ---------- measurements ----------

class MeasurementIn(BaseModel):
    kind: str
    value: float
    ts: datetime | None = None
    notes: str = ""


@router.get("/measurements")
def measurements(kind: str | None = None, session: Session = Depends(get_session)):
    return {"measurements": service.list_measurements(session, kind), "kinds": service.MEASUREMENTS}


@router.post("/measurements", dependencies=auth)
def add_measurement(payload: MeasurementIn, session: Session = Depends(get_session)):
    return service.add_measurement(session, payload.kind, payload.value, payload.ts, payload.notes)


@router.delete("/measurements/{mid}", dependencies=auth)
def delete_measurement(mid: int, session: Session = Depends(get_session)):
    return service.delete_measurement(session, mid)


# ---------- photos and videos (private: always with authentication, reads included) ----------

@router.get("/media", dependencies=auth)
def media(session: Session = Depends(get_session)):
    return {"media": service.list_media(session)}


@router.post("/media", dependencies=auth)
def upload(file: UploadFile, tag: str = Form(""), notes: str = Form(""), session: Session = Depends(get_session)):
    return service.save_media(session, file.file, file.content_type, tag, notes)


@router.get("/media/{media_id}/file", dependencies=auth)
def media_file(media_id: int, session: Session = Depends(get_session)):
    path, mime = service.media_file(session, media_id)
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


@router.delete("/media/{media_id}", dependencies=auth)
def delete_media(media_id: int, session: Session = Depends(get_session)):
    return service.delete_media(session, media_id)
