"""Which AI model the app uses, chosen in Settings and saved on the server (same on every device).

- model: everything — assistant, meal analysis, weekly reports, food groups, fibre estimates.
- photo_model: only the description of meal photos (the analysis then goes on with `model`). It must read images:
  Gemini or Claude through Claude Code.

Not chosen yet: the .env values as before (FOOD_MODEL_ID for the meals, COACH_MODEL_ID for the reports, the first
available model for the assistant, Gemini FOOD_LLM_MODEL for the photos).
"""
import json

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session

from .agent import registry
from .db import get_engine, get_session
from .deps import require_dashboard
from .errors import ServiceError
from .models import Setting, utcnow

KEY = "ai_models"
PHOTO_PROVIDERS = ("gemini", "claude_code")


def _read(session: Session | None = None) -> dict:
    def read(s: Session) -> dict:
        row = s.get(Setting, KEY)
        try:
            out = json.loads(row.value) if row and row.value else {}
        except ValueError:
            out = {}
        return out if isinstance(out, dict) else {}
    if session is not None:
        return read(session)
    try:
        with Session(get_engine()) as s:
            return read(s)
    except Exception as e:   # the choice must never block chat, meals or reports
        print(f"[ai_models] non letti: {e!r}", flush=True)
        return {}


def _known(model_id: str | None, photo: bool = False) -> str | None:
    """The id if it is still an entry of agent_models.json (and reads images, for the photos), else None."""
    if not model_id:
        return None
    entry = next((m for m in registry.load_models() if m.id == model_id), None)
    if entry is None or (photo and entry.provider not in PHOTO_PROVIDERS):
        return None
    return model_id


def model_id(session: Session | None = None) -> str | None:
    return _known(_read(session).get("model"))


def photo_model_id(session: Session | None = None) -> str | None:
    return _known(_read(session).get("photo_model"), photo=True)


def save(session: Session, model: str | None = None, photo_model: str | None = None) -> None:
    current = _read(session)
    if model is not None:
        if not _known(model):
            raise ServiceError(f"Modello sconosciuto: {model}")
        current["model"] = model
    if photo_model is not None:
        if not _known(photo_model, photo=True):
            raise ServiceError(f"Modello non valido per le foto: {photo_model} (servono Gemini o Claude con abbonamento)")
        current["photo_model"] = photo_model
    row = session.get(Setting, KEY) or Setting(key=KEY)
    row.value, row.updated_at = json.dumps(current), utcnow()
    session.add(row)
    session.commit()


def state(session: Session) -> dict:
    from .food import model as food_model
    entries = registry.load_models()
    return {"model": registry.default_model_id(session),
            "photo_model": food_model.photo_entry(session).id,
            "models": [m.public() for m in entries],
            "photo_models": [m.public() for m in food_model.photo_entries()]}


class AiModelsIn(BaseModel):
    model: str | None = None
    photo_model: str | None = None


router = APIRouter(prefix="/api/ai-models", dependencies=[Depends(require_dashboard)])


@router.get("")
def get_ai_models(session: Session = Depends(get_session)):
    return state(session)


@router.put("")
def put_ai_models(payload: AiModelsIn, session: Session = Depends(get_session)):
    save(session, payload.model, payload.photo_model)
    return state(session)
