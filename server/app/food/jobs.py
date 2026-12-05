"""Meal analysis in the background.

The analysis thread does not depend on the HTTP request: it writes steps and result into the FoodAnalysis table and the
client reads them at intervals. Reloading the page or switching tab the analysis continues, and the client picks it up
from where it got to. The draft edited in the preview lives here too, so corrections are not lost.
"""
import json
import threading
import time
from datetime import timedelta

from sqlmodel import Session, select

from ..db import get_engine
from ..errors import NotFound, ServiceError
from ..models import FoodAnalysis, utcnow
from ..timeutil import iso
from . import log

OPEN = ("running", "done", "error")
MAX_DRAFT = 300_000                          # characters: a real draft takes a few KB
_lock = threading.Lock()                     # steps arrive from several threads (two meals analyzed together)


def _public(a: FoodAnalysis, after: int = 0) -> dict:
    steps = json.loads(a.steps or "[]")
    return {"id": a.id, "status": a.status, "query": a.query, "steps": steps[after:], "n_steps": len(steps),
            "result": json.loads(a.result) if a.result else None,
            "draft": json.loads(a.draft) if a.draft else None,
            "error": a.error or None, "created_at": iso(a.created_at)}


def _get(session: Session, analysis_id: int) -> FoodAnalysis:
    a = session.get(FoodAnalysis, analysis_id)
    if not a:
        raise NotFound(f"Analisi {analysis_id} non trovata")
    return a


def _update(analysis_id: int, fn) -> None:
    """Updates the row in its own session (we are in the analysis thread)."""
    with _lock, Session(get_engine()) as s:
        a = s.get(FoodAnalysis, analysis_id)
        if a is None:
            return
        fn(a)
        a.updated_at = utcnow()
        s.add(a)
        s.commit()


def _run(analysis_id: int, query: str, plan) -> None:
    t0 = time.monotonic()

    def emit(icon: str, text: str, level: str = "info"):
        log(f"[food] {icon} {text}")
        step = {"icon": icon, "text": text, "level": level, "t": round(time.monotonic() - t0, 2)}
        _update(analysis_id, lambda a: setattr(a, "steps", json.dumps(json.loads(a.steps or "[]") + [step],
                                                                       ensure_ascii=False)))

    def finish(**fields):
        def apply(a: FoodAnalysis):
            if a.status != "running":            # closed in the meantime (new analysis or Cancel): do not reopen it
                return
            for k, v in fields.items():
                setattr(a, k, v)
        _update(analysis_id, apply)

    try:
        meals = plan(query, emit)
        finish(status="done", result=json.dumps({"meals": meals, "t": round(time.monotonic() - t0, 2)},
                                                ensure_ascii=False))
    except Exception as e:
        log(f"[food] ❌ {e}")
        finish(status="error", error=str(e) or e.__class__.__name__)


def start(session: Session, query: str, plan=None) -> dict:
    """Creates the analysis and starts it in a thread; a previous analysis still open is closed."""
    query = (query or "").strip()
    if len(query) < 3:
        raise ServiceError("Testo troppo corto")
    if plan is None:
        from .day import plan_meals as plan
    for old in session.exec(select(FoodAnalysis).where(FoodAnalysis.status.in_(OPEN))).all():
        old.status = "closed"
        session.add(old)
    a = FoodAnalysis(query=query)
    session.add(a)
    session.commit()
    session.refresh(a)
    threading.Thread(target=_run, args=(a.id, query, plan), daemon=True, name=f"food-analysis-{a.id}").start()
    return _public(a)


def current(session: Session) -> dict | None:
    a = session.exec(select(FoodAnalysis).where(FoodAnalysis.status.in_(OPEN))
                     .order_by(FoodAnalysis.id.desc())).first()
    return _public(a) if a else None


def get(session: Session, analysis_id: int, after: int = 0) -> dict:
    return _public(_get(session, analysis_id), max(after, 0))


def save_draft(session: Session, analysis_id: int, draft: dict) -> dict:
    a = _get(session, analysis_id)
    if a.status != "done":
        raise ServiceError("L'analisi non è conclusa o è già chiusa")
    text = json.dumps(draft, ensure_ascii=False)
    if len(text) > MAX_DRAFT:
        raise ServiceError("Bozza troppo grande")
    a.draft, a.updated_at = text, utcnow()
    session.add(a)
    session.commit()
    return {"ok": True}


def close(session: Session, analysis_id: int) -> dict:
    a = _get(session, analysis_id)
    a.status, a.updated_at = "closed", utcnow()
    session.add(a)
    session.commit()
    return {"closed": analysis_id}


def recover(session: Session) -> None:
    """At startup: analyses left «running» died with the process; those closed more than 30 days ago are thrown away."""
    for a in session.exec(select(FoodAnalysis).where(FoodAnalysis.status == "running")).all():
        a.status, a.error = "error", "Analisi interrotta dal riavvio del server: riprova"
        session.add(a)
    old = utcnow() - timedelta(days=30)
    for a in session.exec(select(FoodAnalysis).where(FoodAnalysis.status == "closed",
                                                     FoodAnalysis.updated_at < old)).all():
        session.delete(a)
    session.commit()
