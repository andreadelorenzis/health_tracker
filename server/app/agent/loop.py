"""Provider-independent agent loop.

  user message → model → read tools run right away → model → ... → reply
                         └ write tools: preview + STOP, until the user confirms

Everything that happens is passed to `emit(event)`: the route streams it to the dashboard.
"""
import json
import threading
from collections import defaultdict
from datetime import datetime
from typing import Callable

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func
from sqlmodel import Session, select

from .. import config, personality
from ..db import get_engine
from ..errors import ServiceError
from ..models import AgentAction, AgentConversation, AgentMessage, utcnow
from . import registry
from .tools import TOOLS, ToolError, allowed
from .tools import write as write_tools
from .types import Msg, ProviderError

MAX_ITERATIONS = 10          # model calls per user message
MAX_WRITES = 5               # write actions proposed per user message
MAX_RESULT_CHARS = 30_000    # beyond this, a tool result is truncated

Emit = Callable[[dict], None]
_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)


def system_prompt() -> str:
    now = datetime.now(config.LOCAL_TZ)
    days = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
    return f"""Sei l'assistente di Health Tracker, la dashboard personale di salute dell'utente: corse e altri
allenamenti registrati dal Galaxy Watch, pasti e integratori. Rispondi in italiano, in modo diretto e conciso.

Oggi è {days[now.weekday()]} {now:%d/%m/%Y}, ore {now:%H:%M} (fuso {config.LOCAL_TZ}).

Regole:
- Ogni numero che citi deve venire da un tool. Non inventare dati; se mancano, dillo.
- Quando l'utente ti chiede com'è andata (allenamenti, sonno, alimentazione, progressi), rispondi da coach: dì
  cosa va bene e chiudi con un punto concreto da migliorare, anche se va già tutto abbastanza bene. Non farlo
  nelle richieste operative (registrare un pasto, cercare un dato, modificare un allenamento).
- Preferisci i tool specifici (list_activities, running_summary, daily_nutrition...). Usa query_sql solo quando
  non bastano, e chiama describe_schema prima se non conosci le colonne.
- Unità nei dati: distanze in metri, durate in secondi, passo in secondi al km, FC in bpm. Nelle risposte usa
  km, min:sec e min/km.
- Le date che passi ai tool sono giorni o orari LOCALI dell'utente.
- Modifiche ai dati: chiama direttamente il tool di scrittura, senza chiedere prima conferma a parole. L'utente
  vede un'anteprima e conferma o rifiuta con un clic. Se rifiuta, non riprovare la stessa azione: chiedi cosa
  vuole cambiare. Una modifica per chiamata; per trovare gli id usa prima i tool di lettura.
- Pasti: prima analyze_meal_text sulla descrizione del pasto, poi passa i suoi items al tool di scrittura (log_meal,
  add_to_meal, save_meal_template...) senza cambiarli, salvo le quantità se l'utente le corregge. Se l'analisi non è
  disponibile, cerca ogni alimento con search_food e componi tu gli items con gli id dei risultati.
- Se l'utente descrive più pasti insieme (es. tutta la giornata), usa log_day_meals: un elemento per pasto con il
  suo tipo (colazione, spuntino mattina, pranzo, spuntino pomeriggio, cena, spuntino sera) e i suoi items (un analyze_meal_text per pasto); l'orario solo se lo dice.
- Non puoi fare operazioni in blocco: se l'utente chiede di modificare molti record, proponine pochi alla volta.
- Palestra: i "workout" sono i blueprint salvati; una "sessione" è un allenamento svolto. Gli id degli esercizi si
  trovano con search_exercises.
""" + _gym_context() + personality.prompt_suffix()


def _gym_context() -> str:
    try:
        from .tools.gym_tools import active_session_prompt
        with Session(get_engine()) as s:
            return active_session_prompt(s)
    except Exception as e:  # the gym context must never block the chat
        print(f"[agent] contesto palestra non disponibile: {e!r}", flush=True)
        return ""


# ---------- persistence ----------

def _history(s: Session, conv_id: int) -> list[Msg]:
    rows = s.exec(select(AgentMessage).where(AgentMessage.conversation_id == conv_id)
                  .order_by(AgentMessage.seq)).all()
    return [Msg.from_dict(json.loads(r.data)) for r in rows]


def _append(s: Session, conv_id: int, msg: Msg, history: list[Msg] | None = None):
    seq = s.exec(select(func.coalesce(func.max(AgentMessage.seq), 0))
                 .where(AgentMessage.conversation_id == conv_id)).one() + 1
    s.add(AgentMessage(conversation_id=conv_id, seq=seq, data=json.dumps(msg.to_dict(), ensure_ascii=False)))
    if conv := s.get(AgentConversation, conv_id):
        conv.updated_at = utcnow()
        s.add(conv)
    s.commit()
    if history is not None:
        history.append(msg)


def action_public(a: AgentAction) -> dict:
    preview = json.loads(a.preview or "{}")
    result = json.loads(a.result) if a.result else None
    return {
        "id": a.id, "conversation_id": a.conversation_id, "tool": a.tool, "status": a.status, "source": a.source,
        "title": preview.get("title", a.tool), "details": preview.get("details") or [],
        "error": result.get("error") if isinstance(result, dict) else None,
        "can_undo": a.status == "approved" and bool(a.undo),
        "created_at": a.created_at.isoformat() + "Z",
        "decided_at": a.decided_at.isoformat() + "Z" if a.decided_at else None,
    }


def _jsonable(value):
    data = jsonable_encoder(value)
    text = json.dumps(data, ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:
        return {"truncated": True, "note": "Risultato troppo lungo: restringi l'intervallo o usa un limite",
                "partial_json": text[:MAX_RESULT_CHARS]}
    return data


def _summary(result) -> str:
    if isinstance(result, dict):
        if "error" in result:
            return result["error"]
        for k, label in (("row_count", "righe"), ("count", "risultati")):
            if k in result:
                return f"{result[k]} {label}" + (" (troncato)" if result.get("truncated") else "")
        for k, v in result.items():
            if isinstance(v, list):
                return f"{len(v)} {k}"
    return "ok"


def _args_label(args: dict) -> str:
    text = ", ".join(f"{k}={v!r}" for k, v in args.items())
    return text if len(text) <= 160 else text[:157] + "…"


# ---------- loop ----------

def _exec_read(s: Session, t, call, step) -> dict | list:
    """Runs a read tool; errors become an {"error": ...} result for the model."""
    step("🔧", f"{t.name}({_args_label(call.args)})")
    try:
        result = _jsonable(t.fn(s, t.validate(call.args)))
        step("📄", f"{t.name}: {_summary(result)}")
    except (ToolError, ServiceError) as e:
        s.rollback()
        result = {"error": str(e)}
        step("⚠️", f"{t.name}: {e}", "warn")
    except Exception as e:  # a bug in a tool must not bring the chat down
        s.rollback()
        print(f"[agent] errore in {t.name}: {e!r}", flush=True)
        result = {"error": f"Errore interno del tool: {e}"}
        step("❌", f"{t.name}: {e}", "error")
    return result


def run_readonly(entry: registry.ModelEntry, system: str, prompt: str, on_step=None) -> tuple[str, dict]:
    """A standalone request with read tools only: no saved conversation, no writes.

    Used by the coach report. Returns (final text, token usage).
    """
    provider = registry.get_provider(entry)
    tools = {t.name: t for t in allowed(entry.tool_set, allow_write=False)}
    specs = [t.spec() for t in tools.values()]
    step = on_step or (lambda *a, **k: None)
    history = [Msg(role="user", text=prompt)]
    usage = {"input": 0, "output": 0}
    with Session(get_engine()) as s:
        for _ in range(MAX_ITERATIONS):
            turn = provider.complete(system, history, specs)
            history.append(Msg(role="assistant", text=turn.text, tool_calls=turn.tool_calls, meta=turn.meta))
            for k in usage:
                usage[k] += turn.usage.get(k, 0)
            if not turn.tool_calls:
                if not turn.text:
                    raise ProviderError("il modello non ha risposto")
                return turn.text, usage
            for call in turn.tool_calls:
                t = tools.get(call.name)
                if call.meta.get("args_error"):
                    result = {"error": call.meta["args_error"]}
                elif t is None:
                    result = {"error": f"Tool '{call.name}' inesistente o non permesso"}
                else:
                    result = _exec_read(s, t, call, step)
                history.append(Msg(role="tool", tool_call_id=call.id, name=call.name, result=result, meta=call.meta))
    raise ProviderError(f"interrotto dopo {MAX_ITERATIONS} passaggi senza una risposta finale")


def _run(s: Session, conv: AgentConversation, entry: registry.ModelEntry, emit: Emit):
    provider = registry.get_provider(entry)
    tools = {t.name: t for t in allowed(entry.tool_set, entry.allow_write)}
    specs = [t.spec() for t in tools.values()]
    history = _history(s, conv.id)
    writes = 0
    step = lambda icon, text, level="info": emit({"type": "step", "icon": icon, "text": text, "level": level})

    for _ in range(MAX_ITERATIONS):
        turn = provider.complete(system_prompt(), history, specs)
        _append(s, conv.id, Msg(role="assistant", text=turn.text, tool_calls=turn.tool_calls, meta=turn.meta),
                history)
        if turn.usage:
            emit({"type": "usage", **turn.usage})
        if turn.text:
            emit({"type": "text", "text": turn.text})
        if not turn.tool_calls:
            if not turn.text:
                emit({"type": "text", "text": "(il modello non ha risposto"
                      + (f": {turn.meta['finish_reason']}" if turn.meta.get("finish_reason") else "") + ")"})
            emit({"type": "done", "conversation_id": conv.id})
            return

        pending = []
        for call in turn.tool_calls:
            t = tools.get(call.name)
            result = None
            if call.meta.get("args_error"):
                result = {"error": call.meta["args_error"]}
                step("⚠️", f"{call.name}: {result['error']}", "warn")
            elif t is None:
                result = {"error": f"Tool '{call.name}' inesistente o non permesso a questo modello"}
                step("⛔", result["error"], "error")
            elif t.kind == "read":
                result = _exec_read(s, t, call, step)
            elif writes >= MAX_WRITES:
                result = {"error": f"Limite di {MAX_WRITES} modifiche per messaggio raggiunto"}
                step("⛔", result["error"], "warn")
            else:
                step("✏️", f"{t.name}({_args_label(call.args)})")
                try:
                    args = t.validate(call.args)
                    preview = t.preview(s, args, step)
                    action = AgentAction(
                        conversation_id=conv.id, tool_call_id=call.id, tool=t.name, model_id=entry.id,
                        args=json.dumps(jsonable_encoder({"args": args.model_dump(), "frozen": preview.args or {}}),
                                        ensure_ascii=False),
                        preview=json.dumps(jsonable_encoder({"title": preview.title, "details": preview.details}),
                                           ensure_ascii=False))
                    s.add(action)
                    s.commit()
                    s.refresh(action)
                    writes += 1
                    pending.append(action)
                    emit({"type": "pending", "action": action_public(action)})
                    continue                     # the reply to the model arrives on confirmation
                except (ToolError, ServiceError) as e:
                    s.rollback()
                    result = {"error": str(e)}
                    step("⚠️", f"{t.name}: {e}", "warn")
            _append(s, conv.id, Msg(role="tool", tool_call_id=call.id, name=call.name, result=result,
                                    meta=call.meta), history)
        if pending:
            emit({"type": "done", "conversation_id": conv.id, "awaiting": [a.id for a in pending]})
            return

    emit({"type": "error", "detail": f"Interrotto dopo {MAX_ITERATIONS} passaggi senza una risposta finale"})


def _guard(fn):
    """Provider or unexpected errors become an "error" event instead of breaking the stream."""
    def wrapper(*args, emit: Emit, **kw):
        try:
            return fn(*args, emit=emit, **kw)
        except (ProviderError, ServiceError) as e:
            emit({"type": "error", "detail": str(e)})
        except Exception as e:
            print(f"[agent] errore: {e!r}", flush=True)
            emit({"type": "error", "detail": f"Errore interno: {e}"})
    return wrapper


def _reject_pending(s: Session, conv_id: int, reason: str):
    for a in s.exec(select(AgentAction).where(AgentAction.conversation_id == conv_id,
                                              AgentAction.status == "pending")).all():
        a.status, a.decided_at = "rejected", utcnow()
        a.result = json.dumps({"error": reason}, ensure_ascii=False)
        s.add(a)
        s.commit()
        _append(s, conv_id, Msg(role="tool", tool_call_id=a.tool_call_id, name=a.tool,
                                result={"error": reason}, meta=_call_meta(s, conv_id, a.tool_call_id)))


def _call_meta(s: Session, conv_id: int, call_id: str) -> dict:
    """Meta of the original tool call (e.g. the Gemini id), to repeat in the reply."""
    for m in reversed(_history(s, conv_id)):
        for c in m.tool_calls:
            if c.id == call_id:
                return c.meta
    return {}


@_guard
def chat(conversation_id: int | None, model_id: str | None, text: str, *, emit: Emit):
    entry = registry.get_model(model_id)
    with Session(get_engine()) as s:
        conv = s.get(AgentConversation, conversation_id) if conversation_id else None
        if conversation_id and conv is None:
            raise ServiceError(f"Conversazione {conversation_id} non trovata")
        if conv is None:
            conv = AgentConversation(model_id=entry.id, title=text.strip()[:80])
            s.add(conv)
            s.commit()
            s.refresh(conv)
        emit({"type": "start", "conversation_id": conv.id, "model": entry.label})
        with _locks[conv.id]:
            conv.model_id = entry.id             # the model can be changed mid-conversation
            s.add(conv)
            _reject_pending(s, conv.id, "L'utente ha scritto un nuovo messaggio invece di confermare")
            _append(s, conv.id, Msg(role="user", text=text.strip()))
            try:                                  # local only, not in the repository: fake replies for video clips
                from . import scripted
            except ImportError:
                scripted = None
            if scripted is not None and scripted.ENABLED:
                return scripted.run(s, conv, emit, _append)
            _run(s, conv, entry, emit)


def execute_action(s: Session, action: AgentAction, approve: bool) -> dict:
    """Runs (or rejects) a pending action and saves its outcome and how to undo it. Returns the result for
    the model. Used by the chat confirmation and by proposals coming from the MCP (agent/proposals.py)."""
    if approve:
        stored = json.loads(action.args)
        t = TOOLS[action.tool]
        try:
            out = t.fn(s, t.validate(stored["args"]), stored.get("frozen") or {})
            result = _jsonable(out.result)
            action.status, action.undo = "approved", json.dumps(out.undo or {}, ensure_ascii=False)
        except (ToolError, ServiceError) as e:
            s.rollback()
            result, action.status = {"error": str(e)}, "failed"
        except Exception as e:
            s.rollback()
            print(f"[agent] errore eseguendo {action.tool}: {e!r}", flush=True)
            result, action.status = {"error": f"Errore interno: {e}"}, "failed"
    else:
        result, action.status = {"error": "L'utente ha rifiutato questa azione"}, "rejected"
    action.decided_at = utcnow()
    action.result = json.dumps(jsonable_encoder(result), ensure_ascii=False)
    s.add(action)
    s.commit()
    s.refresh(action)
    return result


@_guard
def confirm(conversation_id: int, action_id: int, approve: bool, *, emit: Emit):
    with Session(get_engine()) as s:
        conv = s.get(AgentConversation, conversation_id)
        if conv is None:
            raise ServiceError(f"Conversazione {conversation_id} non trovata")
        with _locks[conv.id]:
            action = s.get(AgentAction, action_id)
            if action is None or action.conversation_id != conv.id:
                raise ServiceError("Azione non trovata in questa conversazione")
            if action.status != "pending":
                raise ServiceError(f"Azione già {action.status}")
            emit({"type": "start", "conversation_id": conv.id})

            result = execute_action(s, action, approve)
            emit({"type": "action", "action": action_public(action)})
            _append(s, conv.id, Msg(role="tool", tool_call_id=action.tool_call_id, name=action.tool,
                                    result=result, meta=_call_meta(s, conv.id, action.tool_call_id)))

            still = s.exec(select(AgentAction.id).where(AgentAction.conversation_id == conv.id,
                                                        AgentAction.status == "pending")).all()
            if still:
                emit({"type": "done", "conversation_id": conv.id, "awaiting": list(still)})
                return
            _run(s, conv, registry.get_model(conv.model_id), emit)


def undo_action(s: Session, action_id: int) -> dict:
    action = s.get(AgentAction, action_id)
    if action is None:
        raise ServiceError("Azione non trovata")
    if action.status != "approved" or not action.undo or action.undo == "{}":
        raise ServiceError("Questa azione non si può annullare")
    write_tools.undo(s, json.loads(action.undo))
    action.status = "undone"
    s.add(action)
    s.commit()
    s.refresh(action)
    return action_public(action)
