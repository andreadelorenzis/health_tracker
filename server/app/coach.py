"""Report settimanali scritti dall'assistente, con i soli tool di lettura: quello del coach (allenamento e
recupero) e quello dell'alimentazione (nutrition_report.py). Stessa macchina, prompt e tabella diversi.

Il server non è sempre acceso, quindi niente orario fisso: un thread controlla all'avvio e poi ogni ora, e
genera il report della settimana scorsa se manca ed è passato lunedì alle 06:00 (ora locale).
"""
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session, select

from . import config, modules, personality
from .agent import loop, registry
from .agent.types import ProviderError
from .db import get_engine, get_session
from .deps import require_dashboard
from .errors import ServiceError, Unavailable
from .models import CoachReport, Meal, Run, utcnow
from .timeutil import to_utc_naive


SYSTEM = """Sei il coach personale dell'utente di Health Tracker. Scrivi il report della settimana indicata, in
italiano, rivolgendoti a lui con il tu. Sii concreto e diretto: niente frasi di circostanza.

Come lavorare:
- Leggi i dati con i tool prima di scrivere: i riepiloghi di corsa per settimana, le attività della settimana,
  l'alimentazione giornaliera e gli obiettivi (nutrition_goals), il carico e la prontezza (training_load) e, se
  esistono, i tool del sonno e della palestra. Per i confronti usa le 4
  settimane precedenti.
- Ogni numero deve venire da un tool. Se per una sezione non ci sono dati, scrivilo in una riga e passa oltre.
- Unità nelle risposte: km, min:sec, min/km, bpm, kcal, grammi.

Formato (markdown, 250-350 parole in tutto):
## In breve
Due o tre frasi: com'è andata la settimana.
## Corsa
Volume, passo e frequenza cardiaca, con il confronto con le settimane precedenti.
## Altri allenamenti
## Alimentazione
Una o due frasi: calorie e proteine medie al giorno contro gli obiettivi. Il dettaglio (qualità della dieta,
punteggio, integratori) è nel report dell'alimentazione: non ripeterlo.
## Recupero e carico
Rapporto acuto/cronico e prontezza (training_load), sonno, segnali che suggeriscono uno scarico.
## Per la prossima settimana
Esattamente 3 consigli pratici, in elenco puntato. Anche se la settimana è andata bene: dillo, e indica cosa
migliorare o come consolidare i progressi.
"""


@dataclass
class ReportKind:
    name: str                                     # per i log
    model: type                                   # tabella: CoachReport o NutritionReport
    system: str
    data: tuple                                   # ((Modello, colonna data), ...): serve un dato nelle ultime 5 settimane
    auto: Callable[[], bool]                      # flag di config, letto ogni volta (i test lo cambiano)
    lock: threading.Lock = field(default_factory=threading.Lock)
    module: str | None = None                     # con il modulo spento (app/modules.py) non si genera da solo


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def due_week(now: datetime | None = None) -> date | None:
    """Lunedì della settimana da riportare, se è già passato lunedì alle 06:00; altrimenti None."""
    now = now or datetime.now(config.LOCAL_TZ)
    this_monday = monday(now.date())
    if now < datetime.combine(this_monday, datetime.min.time(), now.tzinfo) + timedelta(hours=6):
        return None
    return this_monday - timedelta(days=7)


def report_dict(r) -> dict:
    start = date.fromisoformat(r.week_start)
    return {"id": r.id, "week_start": r.week_start, "week_end": (start + timedelta(days=6)).isoformat(),
            "model_id": r.model_id, "content": r.content, "usage": json.loads(r.usage or "{}"),
            "created_at": r.created_at.isoformat() + "Z"}


def _model() -> registry.ModelEntry:
    entry = registry.get_model(config.COACH_MODEL_ID or None)
    if problem := entry.problem():
        raise Unavailable(f"Nessun modello disponibile per il report ({entry.label}: {problem})")
    return entry


def _has_data(session: Session, week_start: date, kind: "ReportKind | None" = None) -> bool:
    kind = kind or COACH
    lo = to_utc_naive(datetime.combine(week_start - timedelta(days=28), datetime.min.time()))
    hi = to_utc_naive(datetime.combine(week_start + timedelta(days=7), datetime.min.time()))
    return any(session.exec(select(model.id).where(col >= lo, col < hi).limit(1)).first() is not None
               for model, col in kind.data)


def generate(week_start: date, force: bool = False, kind: "ReportKind | None" = None) -> dict:
    """Genera (o restituisce, se c'è già) il report della settimana che inizia quel lunedì."""
    kind = kind or COACH
    Report = kind.model
    week_start = monday(week_start)
    if week_start + timedelta(days=7) > datetime.now(config.LOCAL_TZ).date():
        raise ServiceError("La settimana non è ancora conclusa")
    with kind.lock, Session(get_engine()) as session:
        existing = session.exec(select(Report).where(Report.week_start == week_start.isoformat())).first()
        if existing and not force:
            return report_dict(existing)
        entry = _model()
        end = week_start + timedelta(days=6)
        prompt = (f"Scrivi il report della settimana da lunedì {week_start:%d/%m/%Y} a domenica {end:%d/%m/%Y} "
                  f"(date ISO: {week_start.isoformat()} … {end.isoformat()}).")
        try:
            text, usage = loop.run_readonly(entry, kind.system + personality.prompt_suffix(session), prompt)
        except ProviderError as e:
            raise Unavailable(f"Report non generato: {e}") from e
        report = existing or Report(week_start=week_start.isoformat())
        report.model_id, report.content = entry.id, text
        report.usage, report.created_at = json.dumps(usage), utcnow()
        session.add(report)
        session.commit()
        session.refresh(report)
        return report_dict(report)


def maybe_generate(now: datetime | None = None, kind: "ReportKind | None" = None) -> dict | None:
    """Chiamata dal thread in background: genera il report dovuto, se manca e ci sono dati."""
    kind = kind or COACH
    week = due_week(now)
    if week is None:
        return None
    with Session(get_engine()) as session:
        if session.exec(select(kind.model.id).where(kind.model.week_start == week.isoformat())).first():
            return None
        if not _has_data(session, week, kind):
            return None
    try:
        _model()
    except ServiceError:
        return None                               # nessun modello configurato: riprova al prossimo giro
    return generate(week, kind=kind)


COACH = ReportKind("coach", CoachReport, SYSTEM, ((Run, Run.start_time), (Meal, Meal.eaten_at)),
                   lambda: config.COACH_AUTO)
KINDS: list[ReportKind] = [COACH]               # nutrition_report.py aggiunge il suo
_started = False


def start_scheduler():
    """Un solo thread per tutti i report; ognuno ha il suo flag (COACH_AUTO, NUTRITION_REPORT_AUTO)."""
    global _started
    if _started or not any(k.auto() for k in KINDS):
        return
    _started = True

    def worker():
        time.sleep(60)                            # lascia partire il server
        while True:
            for kind in KINDS:
                if not kind.auto() or (kind.module and not modules.is_on(kind.module)):
                    continue
                try:
                    if report := maybe_generate(kind=kind):
                        print(f"[{kind.name}] report della settimana {report['week_start']} generato", flush=True)
                except Exception as e:
                    print(f"[{kind.name}] report non generato: {e}", flush=True)
            time.sleep(3600)

    threading.Thread(target=worker, daemon=True, name="reports").start()


# ---------- API ----------

def make_router(kind: ReportKind, prefix: str) -> APIRouter:
    r = APIRouter(prefix=prefix)
    Report = kind.model

    @r.get("/reports")
    def reports(limit: int = Query(12, ge=1, le=104), session: Session = Depends(get_session)):
        rows = session.exec(select(Report).order_by(Report.week_start.desc()).limit(limit)).all()
        return {"reports": [report_dict(x) for x in rows], "due_week": (w := due_week()) and w.isoformat()}

    @r.get("/reports/latest")
    def latest(session: Session = Depends(get_session)):
        x = session.exec(select(Report).order_by(Report.week_start.desc())).first()
        return {"report": report_dict(x) if x else None}

    @r.post("/reports/generate", dependencies=[Depends(require_dashboard)])
    def generate_now(week_start: date | None = None, force: bool = True):
        """Genera o rigenera il report. Senza week_start: l'ultima settimana conclusa."""
        week = week_start or monday(datetime.now(config.LOCAL_TZ).date()) - timedelta(days=7)
        return generate(week, force=force, kind=kind)

    return r


router = make_router(COACH, "/api/coach")

