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


# ---------- esercizi ----------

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


# ---------- blueprint ----------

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


# ---------- sessioni ----------

class StartIn(BaseModel):
    template_id: int | None = None
    name: str | None = Field(None, max_length=120)
    id: str | None = None                      # UUID scelto dal client (facoltativo)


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
    # i blocchi del workout di partenza: la modalità workout ne legge durate (EMOM/AMRAP) e intervalli
    d["template_blocks"] = json.loads(a.template_snapshot or "{}").get("blocks", [])
    return {"session": d}


@router.get("/sessions/history")
def history(limit: int = Query(15, ge=1, le=50), session: Session = Depends(get_session)):
    """Storico compatto per l'orologio (via HealthSync): ultimi allenamenti completati con serie fatte e battito."""
    return {"sessions": service.watch_history(session, limit)}


@router.get("/sessions/active/rev")
def active_rev(session: Session = Depends(get_session)):
    """Solo id e revisione dell'allenamento in corso: dashboard e orologio la chiedono ogni pochi secondi e
    scaricano la sessione intera solo se è cambiata."""
    a = service.active_session(session)
    return {"id": a.id, "rev": a.rev} if a else {"id": None, "rev": None}


@router.get("/sessions/{session_id}")
def get_session_detail(session_id: str, session: Session = Depends(get_session)):
    d = service.session_dict(session, session_id)
    d["last"] = service.last_performance(session, [e["exercise_id"] for e in d["exercises"]])
    if d["status"] == "completed":
        d["records"] = service.session_records(session, session_id)
    return d


@router.put("/sessions/{session_id}", dependencies=auth)
def put(session_id: str, payload: SessionDoc, session: Session = Depends(get_session)):
    """Salva la sessione intera (idempotente): la usano la modalità workout e la sincronizzazione delle app."""
    out = service.put_session(session, session_id, payload)
    if out["status"] == "completed":
        out["records"] = service.session_records(session, session_id)
    return out


@router.delete("/sessions/{session_id}", dependencies=auth)
def delete_session(session_id: str, session: Session = Depends(get_session)):
    return service.delete_session(session, session_id)


class ToTemplateIn(BaseModel):
    template_id: int | None = None             # aggiorna questo blueprint; vuoto = crea un blueprint nuovo
    name: str | None = Field(None, max_length=120)


@router.post("/sessions/{session_id}/to-template", dependencies=auth)
def to_template(session_id: str, payload: ToTemplateIn, session: Session = Depends(get_session)):
    return service.template_from_session(session, session_id, payload.template_id, payload.name)


@router.get("/progress")
def progress(days: int = Query(30, ge=7, le=365), session: Session = Depends(get_session)):
    return service.progress(session, days)


# ---------- misure ----------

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


# ---------- foto e video (privati: sempre con autenticazione, anche in lettura) ----------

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
