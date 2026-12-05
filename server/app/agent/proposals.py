"""Edit proposals from MCP clients (e.g. «log lunch» from Claude Desktop).

The MCP never writes to the database: a write tool called via MCP only computes the preview, as in chat,
and saves a pending action (AgentAction with source="mcp"). It is approved or rejected only from the dashboard, which
has its own authentication: no MCP tool can confirm. Approved actions end up in the assistant's change
log, with «Undo change».

Safeguards: MCP_PROPOSALS off by default (the MCP stays read-only) and at most MCP_PROPOSALS_MAX
pending proposals. In the worst case whoever has the MCP token creates proposals to discard, but cannot touch the data.
"""
import json
import uuid

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func
from sqlmodel import Session, select

from .. import config
from ..errors import NotFound, ServiceError
from ..models import AgentAction
from . import loop
from .tools import ToolError, allowed

SOURCE = "mcp"


def write_tools():
    return [t for t in allowed("full", allow_write=True) if t.kind == "write"]


def pending_count(session: Session) -> int:
    return session.exec(select(func.count()).select_from(AgentAction)
                        .where(AgentAction.source == SOURCE, AgentAction.status == "pending")).one()


def create(session: Session, name: str, arguments: dict) -> dict:
    """Validates, computes the preview (without writing) and saves the pending proposal."""
    if not config.MCP_PROPOSALS:
        raise ToolError("Le proposte di modifica via MCP sono disattivate (MCP_PROPOSALS)")
    tool = next((t for t in write_tools() if t.name == name), None)
    if tool is None:
        raise ToolError(f"Tool di scrittura '{name}' inesistente")
    if pending_count(session) >= config.MCP_PROPOSALS_MAX:
        raise ToolError(f"Ci sono già {config.MCP_PROPOSALS_MAX} proposte in attesa: falle approvare o rifiutare "
                        "nella dashboard prima di proporne altre")
    args = tool.validate(arguments)
    preview = tool.preview(session, args, lambda *a, **k: None)
    action = AgentAction(
        conversation_id=0, source=SOURCE, tool_call_id=f"mcp-{uuid.uuid4().hex[:12]}", tool=tool.name, model_id="mcp",
        args=json.dumps(jsonable_encoder({"args": args.model_dump(), "frozen": preview.args or {}}), ensure_ascii=False),
        preview=json.dumps(jsonable_encoder({"title": preview.title, "details": preview.details}), ensure_ascii=False))
    session.add(action)
    session.commit()
    session.refresh(action)
    return {"proposal_id": action.id, "status": "pending", "title": preview.title, "details": preview.details,
            "note": "Proposta salvata: non è ancora stata applicata. L'utente la approva o la rifiuta nella dashboard."}


def list_pending(session: Session) -> list[dict]:
    rows = session.exec(select(AgentAction).where(AgentAction.source == SOURCE, AgentAction.status == "pending")
                        .order_by(AgentAction.id)).all()
    return [loop.action_public(a) for a in rows]


def decide(session: Session, action_id: int, approve: bool) -> dict:
    action = session.get(AgentAction, action_id)
    if action is None or action.source != SOURCE:
        raise NotFound("Proposta non trovata")
    if action.status != "pending":
        raise ServiceError(f"Proposta già {action.status}")
    loop.execute_action(session, action, approve)
    return loop.action_public(action)
