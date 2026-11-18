"""Analisi dei pasti in background.

Il thread dell'analisi non dipende dalla richiesta HTTP: scrive passi e risultato nella tabella FoodAnalysis e il
client li legge a intervalli. Ricaricando la pagina o cambiando scheda l'analisi continua, e il client la riprende
dal punto in cui è arrivata. Anche la bozza modificata nell'anteprima sta qui, così le correzioni non si perdono.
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

OPEN = ("running", "done", "error")
MAX_DRAFT = 300_000                          # caratteri: una bozza vera ne occupa pochi KB
_lock = threading.Lock()                     # i passi arrivano da più thread (due pasti analizzati insieme)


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
    """Modifica la riga in una sessione propria (siamo nel thread dell'analisi)."""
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
        print(f"[food] {icon} {text}", flush=True)
        step = {"icon": icon, "text": text, "level": level, "t": round(time.monotonic() - t0, 2)}
        _update(analysis_id, lambda a: setattr(a, "steps", json.dumps(json.loads(a.steps or "[]") + [step],
                                                                       ensure_ascii=False)))

    def finish(**fields):
        def apply(a: FoodAnalysis):
            if a.status != "running":            # chiusa nel frattempo (nuova analisi o Annulla): non riaprirla
                return
            for k, v in fields.items():
                setattr(a, k, v)
        _update(analysis_id, apply)

    try:
        meals = plan(query, emit)
        finish(status="done", result=json.dumps({"meals": meals, "t": round(time.monotonic() - t0, 2)},
                                                ensure_ascii=False))
    except Exception as e:
        print(f"[food] ❌ {e}", flush=True)
        finish(status="error", error=str(e) or e.__class__.__name__)


def start(session: Session, query: str, plan=None) -> dict:
    """Crea l'analisi e la avvia in un thread; un'eventuale analisi precedente ancora aperta viene chiusa."""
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
    """All'avvio: le analisi rimaste «running» sono morte col processo; quelle chiuse da più di 30 giorni si buttano."""
    for a in session.exec(select(FoodAnalysis).where(FoodAnalysis.status == "running")).all():
        a.status, a.error = "error", "Analisi interrotta dal riavvio del server: riprova"
        session.add(a)
    old = utcnow() - timedelta(days=30)
    for a in session.exec(select(FoodAnalysis).where(FoodAnalysis.status == "closed",
                                                     FoodAnalysis.updated_at < old)).all():
        session.delete(a)
    session.commit()
