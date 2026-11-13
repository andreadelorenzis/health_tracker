"""Layout della Dashboard (home): quali card, in che ordine, con che titolo. Salvato sul server, così
telefono e PC vedono la stessa dashboard. Il catalogo delle card e il layout predefinito stanno nel frontend
(web/dashboard.js): qui si valida e si conserva soltanto."""
import json

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session

from .db import get_session
from .deps import require_dashboard
from .models import Setting, utcnow

router = APIRouter(prefix="/api/dashboard")
KEY = "dashboard_layout"


class Card(BaseModel):
    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    type: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")
    title: str | None = Field(None, max_length=60)
    size: str = Field("normal", pattern=r"^(normal|wide|full)$")
    opts: dict[str, str | int | float | bool | None] = Field(default_factory=dict)

    @field_validator("opts")
    @classmethod
    def _small(cls, v):
        if len(v) > 10 or len(json.dumps(v)) > 600:
            raise ValueError("troppe impostazioni per una card")
        return v


class Layout(BaseModel):
    layout: list[Card] = Field(max_length=40)

    @field_validator("layout")
    @classmethod
    def _unique_ids(cls, v):
        if len({c.id for c in v}) != len(v):
            raise ValueError("id delle card duplicati")
        return v


@router.get("")
def get_layout(session: Session = Depends(get_session)):
    row = session.get(Setting, KEY)
    return {"layout": json.loads(row.value) if row else None}      # None = usa il layout predefinito


@router.put("", dependencies=[Depends(require_dashboard)])
def save_layout(payload: Layout, session: Session = Depends(get_session)):
    row = session.get(Setting, KEY) or Setting(key=KEY)
    row.value = json.dumps([c.model_dump() for c in payload.layout], ensure_ascii=False)
    row.updated_at = utcnow()
    session.add(row)
    session.commit()
    return {"layout": json.loads(row.value)}


@router.delete("", dependencies=[Depends(require_dashboard)])
def reset_layout(session: Session = Depends(get_session)):
    if row := session.get(Setting, KEY):
        session.delete(row)
        session.commit()
    return {"layout": None}
