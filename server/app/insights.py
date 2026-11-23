"""Analisi derivate: carico di allenamento e prontezza, obiettivi nutrizionali.

Carico (metodo sRPE): ogni attività vale minuti × intensità (scala 1-10). L'intensità viene dalla fatica
percepita della sessione di palestra se c'è, altrimenti dalla FC media rispetto alla FC massima, altrimenti da
un valore tipico per il tipo di attività. Rapporto acuto/cronico = carico degli ultimi 7 giorni / media
settimanale delle ultime 4 settimane: 0,8-1,3 è la zona di solito considerata sicura, sopra 1,5 il rischio
di sovraccarico cresce.

Prontezza (0-100): HRV e FC nel sonno della notte rispetto alla propria media dei 30 giorni prima, più la
durata del sonno rispetto a 7 ore e mezza. È una stima semplice, non un dato medico.
"""
import json
from typing import Literal
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from . import config
from .activities import visible
from .db import get_session
from .deps import require_dashboard
from .healthdata.models import Metric, SleepSession
from .models import Run, Setting, utcnow
from .timeutil import local

router = APIRouter()

TYPE_RPE = {"running": 6, "treadmill": 6, "cycling": 5, "swimming": 6, "strength": 6, "workout": 6, "hiking": 4,
            "elliptical": 5, "yoga": 2, "walking": 2, "other": 4}
SLEEP_TARGET_MIN = 450


def _today() -> date:
    return datetime.now(config.LOCAL_TZ).date()


def _intensity(run: Run, gym_rpe: float | None) -> float:
    if gym_rpe:
        return gym_rpe
    if run.avg_hr and config.HR_MAX:
        frac = run.avg_hr / config.HR_MAX
        # 50% FCmax ≈ 1, 95% ≈ 10
        return max(1.0, min(10.0, (frac - 0.5) / 0.45 * 9 + 1))
    base = TYPE_RPE.get(run.exercise_type, 4)
    return base - 1 if run.auto_detected else base


def daily_load(session: Session, start: date, end: date) -> dict[date, float]:
    from .gym.models import WorkoutSession
    lo = datetime.combine(start - timedelta(days=1), datetime.min.time())
    hi = datetime.combine(end + timedelta(days=2), datetime.min.time())
    rpe = {w.run_id: w.rpe for w in session.exec(select(WorkoutSession).where(WorkoutSession.run_id != None)).all()}  # noqa: E711
    out: dict[date, float] = defaultdict(float)
    for r in session.exec(select(Run).where(Run.start_time >= lo, Run.start_time < hi, visible())).all():
        d = local(r.start_time).date()
        if start <= d <= end:
            minutes = (r.duration_s or (r.end_time - r.start_time).total_seconds()) / 60
            out[d] += minutes * _intensity(r, rpe.get(r.id))
    return out


def _daily_metric(session: Session, metric: str, start: date, end: date) -> dict[date, float]:
    rows = session.exec(select(Metric).where(Metric.metric == metric, Metric.ts >= datetime.combine(start, datetime.min.time()),
                                             Metric.ts < datetime.combine(end + timedelta(days=1), datetime.min.time()))).all()
    return {r.ts.date(): r.value for r in rows}


def _night_hrv(session: Session, start: date, end: date) -> dict[date, float]:
    """HRV media durante il sonno principale di ogni notte (giorno del risveglio), dai valori RMSSD."""
    out = {}
    sleeps = session.exec(select(SleepSession).where(SleepSession.is_nap == False,  # noqa: E712
                                                     SleepSession.end_time >= datetime.combine(start - timedelta(days=1), datetime.min.time()),
                                                     SleepSession.end_time < datetime.combine(end + timedelta(days=2), datetime.min.time()))).all()
    for s in sleeps:
        vals = session.exec(select(Metric.value).where(Metric.metric == "hrv_rmssd", Metric.ts >= s.start_time,
                                                       Metric.ts <= s.end_time)).all()
        if vals:
            out[local(s.end_time).date()] = statistics.fmean(vals)
    return out


def _night_sleep(session: Session, start: date, end: date) -> dict[date, float]:
    out: dict[date, float] = defaultdict(float)
    for s in session.exec(select(SleepSession).where(SleepSession.is_nap == False,  # noqa: E712
                                                     SleepSession.end_time >= datetime.combine(start - timedelta(days=1), datetime.min.time()))).all():
        d = local(s.end_time).date()
        if start <= d <= end:
            out[d] += s.duration_min or 0
    return out


def _z(value, history: list[float]) -> float | None:
    if value is None or len(history) < 5:
        return None
    sd = statistics.pstdev(history) or 1.0
    return (value - statistics.fmean(history)) / sd


def load_and_readiness(session: Session, days: int = 60) -> dict:
    end = _today()
    start = end - timedelta(days=days - 1)
    first = start - timedelta(days=35)                    # storia per il carico cronico e per le medie di base
    load = daily_load(session, first, end)
    hrv = _daily_metric(session, "sleeping_hrv", first, end) or {}
    hrv_night = _night_hrv(session, first, end)
    for d, v in hrv_night.items():
        hrv.setdefault(d, v)
    rhr = _daily_metric(session, "sleeping_hr", first, end)
    sleep = _night_sleep(session, first, end)

    series = []
    for n in range(days):
        d = start + timedelta(days=n)
        acute = sum(load.get(d - timedelta(days=i), 0) for i in range(7))
        chronic = sum(load.get(d - timedelta(days=i), 0) for i in range(28)) / 4
        base = [d - timedelta(days=i) for i in range(1, 31)]
        hz = _z(hrv.get(d), [hrv[x] for x in base if x in hrv])
        rz = _z(rhr.get(d), [rhr[x] for x in base if x in rhr])
        sl = sleep.get(d)
        readiness = None
        if hz is not None or rz is not None or sl:
            score = 60.0
            if hz is not None:
                score += max(-25, min(20, 10 * hz))
            if rz is not None:
                score -= max(-15, min(20, 8 * rz))
            if sl:
                score += max(-20, min(10, (sl / SLEEP_TARGET_MIN - 1) * 40))
            readiness = round(max(0, min(100, score)))
        series.append({
            "date": d.isoformat(), "load": round(load.get(d, 0)), "acute": round(acute), "chronic": round(chronic),
            "ratio": round(acute / chronic, 2) if chronic >= 30 else None,
            "readiness": readiness, "hrv": round(hrv[d], 1) if d in hrv else None,
            "resting_hr": round(rhr[d], 1) if d in rhr else None, "sleep_min": round(sl) if sl else None,
            "hrv_z": round(hz, 2) if hz is not None else None, "rhr_z": round(rz, 2) if rz is not None else None,
        })

    last = series[-1]
    last_ready = next((s for s in reversed(series) if s["readiness"] is not None), None)
    alerts = []
    if last["ratio"] is not None and last["ratio"] > 1.5:
        alerts.append(f"Carico degli ultimi 7 giorni molto sopra la media delle ultime 4 settimane (rapporto {last['ratio']}): "
                      "rischio di sovraccarico, valuta un giorno leggero.")
    elif last["ratio"] is not None and last["ratio"] < 0.8 and last["chronic"] >= 100:
        alerts.append(f"Carico in calo (rapporto {last['ratio']}): bene se è una settimana di scarico voluta.")
    low = [s for s in series[-3:] if s["readiness"] is not None and s["readiness"] < 45]
    if len(low) >= 2:
        alerts.append("Prontezza bassa per più giorni: sonno, HRV o FC a riposo indicano un recupero incompleto.")
    hz_recent = [s["hrv_z"] for s in series[-3:] if s["hrv_z"] is not None]
    if len(hz_recent) >= 2 and all(z < -1 for z in hz_recent):
        alerts.append("HRV sotto la tua media per più notti di fila.")
    zone = (None if last["ratio"] is None else "basso" if last["ratio"] < 0.8 else "ottimale" if last["ratio"] <= 1.3
            else "attenzione" if last["ratio"] <= 1.5 else "rischio")
    return {"days": days, "series": series, "today": {**last, "zone": zone},
            "last_readiness": last_ready, "alerts": alerts}


@router.get("/api/load")
def load_api(days: int = Query(60, ge=14, le=365), session: Session = Depends(get_session)):
    return load_and_readiness(session, days)


# ---------- obiettivi nutrizionali ----------

GOALS_KEY = "nutrition_goals"


GOAL_TYPES = {"healthy": "Dieta sana (default)", "cut": "Dimagrire", "maintain": "Mantenere", "bulk": "Mettere su massa"}

# Obiettivi della dieta sana per un adulto medio, usati per ogni valore che l'utente non imposta: assunzioni di
# riferimento UE (Reg. 1169/2011, allegato XIII) per 2000 kcal, più le fibre raccomandate da EFSA (25 g).
DEFAULT_TARGETS = {"calories": 2000, "protein": 50, "carbs": 260, "fat": 70, "fiber": 25}


class Goals(BaseModel):
    goal: Literal["healthy", "cut", "maintain", "bulk"] = Field(
        "healthy", description="Obiettivo: healthy (dieta sana, il default), cut (dimagrire), maintain (mantenere il "
                               "peso) o bulk (mettere su massa)")
    target_rate_pct: float | None = Field(None, ge=-1.5, le=1.0, description="Variazione di peso voluta in % del peso "
                                          "a settimana (es. -0.5 per dimagrire, 0.3 per la massa); vuoto = valore tipico")
    calories: float | None = Field(None, ge=500, le=8000)
    protein_g: float | None = Field(None, ge=10, le=500, description="Proteine al giorno in grammi")
    protein_g_per_kg: float | None = Field(None, ge=0.3, le=4, description="In alternativa: grammi per kg di peso")
    carbs_g: float | None = Field(None, ge=0, le=1500)
    fat_g: float | None = Field(None, ge=0, le=500)
    fiber_g: float | None = Field(None, ge=0, le=150)


def latest_weight(session: Session) -> float | None:
    from .gym.models import BodyMeasurement
    m = session.exec(select(BodyMeasurement).where(BodyMeasurement.kind == "weight").order_by(BodyMeasurement.ts.desc())).first()
    s = session.exec(select(Metric).where(Metric.metric == "weight").order_by(Metric.ts.desc())).first()
    best = max([x for x in (m and (m.ts, m.value), s and (s.ts, s.value)) if x], default=None)
    return best[1] if best else None


KCAL_PER_G = {"protein": 4, "carbs": 4, "fat": 9}


def fill_targets(own: dict) -> dict:
    """Obiettivi completi dai valori impostati dall'utente (None = non impostato).

    I macro impostati restano fissi; le kcal che avanzano si dividono tra proteine, carboidrati e grassi non impostati
    nella proporzione della dieta sana (in kcal: proteine 200, carboidrati 1040, grassi 630), così la somma dei macro
    torna sempre alle calorie. Le fibre si scalano sulle calorie. Senza niente di impostato valgono i riferimenti UE
    così come sono (50/260/70 g, che sommati fanno 1870 kcal: il resto delle 2000 sono fibre e arrotondamenti).
    """
    if not any(own.get(k) for k in ("calories", *KCAL_PER_G)):
        return {k: own.get(k) or v for k, v in DEFAULT_TARGETS.items()}
    kcal = own.get("calories") or DEFAULT_TARGETS["calories"]
    out = {"calories": kcal}
    free = [k for k in KCAL_PER_G if not own.get(k)]
    left = max(kcal - sum(own[k] * KCAL_PER_G[k] for k in KCAL_PER_G if own.get(k)), 0)
    weight = sum(DEFAULT_TARGETS[k] * KCAL_PER_G[k] for k in free)
    for k in KCAL_PER_G:
        out[k] = own[k] if own.get(k) else round(left * DEFAULT_TARGETS[k] * KCAL_PER_G[k] / weight / KCAL_PER_G[k])
    out["fiber"] = own.get("fiber") or round(DEFAULT_TARGETS["fiber"] * kcal / DEFAULT_TARGETS["calories"])
    return out


def get_goals(session: Session) -> dict:
    row = session.get(Setting, GOALS_KEY)
    goals = Goals.model_validate(json.loads(row.value)) if row else Goals()
    weight = latest_weight(session)
    protein = goals.protein_g
    if goals.protein_g_per_kg and weight:
        protein = round(goals.protein_g_per_kg * weight)
    own = {"calories": goals.calories, "protein": protein, "carbs": goals.carbs_g, "fat": goals.fat_g, "fiber": goals.fiber_g}
    return {"goals": goals.model_dump(), "weight_kg": weight, "targets": fill_targets(own),
            "defaults": {k: not v for k, v in own.items()}, "default_targets": DEFAULT_TARGETS}


def save_goals(session: Session, goals: Goals) -> dict:
    row = session.get(Setting, GOALS_KEY) or Setting(key=GOALS_KEY)
    row.value, row.updated_at = goals.model_dump_json(), utcnow()
    session.add(row)
    session.commit()
    return get_goals(session)


def goal_progress(session: Session, days: int = 7) -> dict:
    """Giorni recenti rispetto agli obiettivi, con l'avviso sulle proteine nei giorni di palestra."""
    from .food.service import meals_daily
    from .gym.models import WorkoutSession
    g = get_goals(session)
    t = g["targets"]
    rows = meals_daily(session, days)
    gym_days = {local(w.started_at).date().isoformat() for w in session.exec(select(WorkoutSession).where(
        WorkoutSession.status == "completed", WorkoutSession.started_at >= utcnow() - timedelta(days=days + 1))).all()}
    strength_days = {local(r.start_time).date().isoformat() for r in session.exec(select(Run).where(
        Run.exercise_type.in_(("strength", "workout")), Run.start_time >= utcnow() - timedelta(days=days + 1))).all()}
    out, alerts = [], []
    for d in rows:
        gym = d["date"] in gym_days or d["date"] in strength_days
        pct = {k: round(d[k] / t[k] * 100) if t.get(k) else None for k in ("calories", "protein", "carbs", "fat", "fiber")}
        low_protein = bool(gym and t["protein"] and d["meals"] and d["protein"] < 0.8 * t["protein"])
        out.append({"date": d["date"], "meals": d["meals"], "gym": gym, "percent": pct, "low_protein_on_gym_day": low_protein,
                    **{k: d[k] for k in ("calories", "protein", "carbs", "fat", "fiber")}})
        if low_protein:
            alerts.append(f"{d['date']}: giorno di palestra con {d['protein']:.0f} g di proteine su {t['protein']:.0f} g di obiettivo.")
    return {**g, "days": out, "alerts": alerts}


@router.get("/api/food/goals")
def goals_api(days: int = Query(7, ge=1, le=60), session: Session = Depends(get_session)):
    return goal_progress(session, days)


@router.put("/api/food/goals", dependencies=[Depends(require_dashboard)])
def put_goals(payload: Goals, session: Session = Depends(get_session)):
    save_goals(session, payload)
    return goal_progress(session)
