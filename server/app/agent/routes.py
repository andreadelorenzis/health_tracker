"""API dell'assistente. Tutto con token: anche le sole domande consumano credito del provider."""
import json
import queue
import threading

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..db import get_session
from ..deps import require_dashboard
from ..errors import NotFound
from ..models import AgentAction, AgentConversation
from . import loop, registry
from .types import Msg

router = APIRouter(prefix="/api/agent", dependencies=[Depends(require_dashboard)])


def _stream(target, *args) -> StreamingResponse:
    """Esegue il loop in un thread e manda gli eventi come NDJSON, una riga per evento."""
    events: queue.Queue = queue.Queue()

    def worker():
        try:
            target(*args, emit=events.put)
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while (ev := events.get()) is not None:
            yield json.dumps(ev, ensure_ascii=False, default=str) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/models")
def models():
    entries = registry.load_models()
    default = next((m.id for m in entries if m.problem() is None), None)
    return {"models": [m.public() for m in entries], "default": default}


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None
    model_id: str | None = None


@router.post("/chat")
def chat(payload: ChatIn):
    return _stream(loop.chat, payload.conversation_id, payload.model_id, payload.message)


class ConfirmIn(BaseModel):
    conversation_id: int
    action_id: int
    approve: bool


@router.post("/confirm")
def confirm(payload: ConfirmIn):
    return _stream(loop.confirm, payload.conversation_id, payload.action_id, payload.approve)


@router.get("/conversations")
def conversations(limit: int = Query(30, le=200), session: Session = Depends(get_session)):
    rows = session.exec(select(AgentConversation).order_by(AgentConversation.updated_at.desc()).limit(limit)).all()
    return {"conversations": [{"id": c.id, "title": c.title, "model_id": c.model_id,
                               "updated_at": c.updated_at.isoformat() + "Z"} for c in rows]}


def _display(history: list[Msg]) -> list[dict]:
    """Messaggi da mostrare: domande, risposte e i passi (tool chiamati), senza i risultati grezzi."""
    out = []
    for m in history:
        if m.role == "user":
            out.append({"role": "user", "text": m.text})
        elif m.role == "assistant":
            out.append({"role": "assistant", "text": m.text,
                        "tools": [{"name": c.name, "args": c.args} for c in m.tool_calls]})
    return out


@router.get("/conversations/{conv_id}")
def conversation(conv_id: int, session: Session = Depends(get_session)):
    conv = session.get(AgentConversation, conv_id)
    if conv is None:
        raise NotFound("Conversazione non trovata")
    actions = session.exec(select(AgentAction).where(AgentAction.conversation_id == conv_id)
                           .order_by(AgentAction.id)).all()
    return {"id": conv.id, "title": conv.title, "model_id": conv.model_id,
            "messages": _display(loop._history(session, conv_id)),
            "actions": [loop.action_public(a) for a in actions]}


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: int, session: Session = Depends(get_session)):
    conv = session.get(AgentConversation, conv_id)
    if conv is None:
        raise NotFound("Conversazione non trovata")
    session.delete(conv)                         # i messaggi vanno via in cascata, il log azioni resta
    session.commit()
    return {"deleted": conv_id}


@router.get("/actions")
def actions(limit: int = Query(50, le=500), session: Session = Depends(get_session)):
    rows = session.exec(select(AgentAction).order_by(AgentAction.id.desc()).limit(limit)).all()
    return {"actions": [loop.action_public(a) for a in rows]}


@router.post("/actions/{action_id}/undo")
def undo(action_id: int, session: Session = Depends(get_session)):
    return loop.undo_action(session, action_id)


# ---------- proposte dall'MCP: si decidono solo qui (autenticazione della dashboard) ----------

class DecideIn(BaseModel):
    approve: bool


@router.get("/proposals")
def list_proposals(session: Session = Depends(get_session)):
    from . import proposals
    return {"proposals": proposals.list_pending(session)}


@router.post("/proposals/{action_id}")
def decide_proposal(action_id: int, payload: DecideIn, session: Session = Depends(get_session)):
    from . import proposals
    return proposals.decide(session, action_id, payload.approve)
