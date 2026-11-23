"""Tool per carico, prontezza e obiettivi nutrizionali."""
from pydantic import BaseModel, Field
from sqlmodel import Session

from ... import insights
from .registry import Preview, WriteResult, tool
from .write import UNDO


class LoadIn(BaseModel):
    days: int = Field(28, ge=14, le=120, description="Quanti giorni di serie restituire")


@tool("read")
def training_load(session: Session, a: LoadIn):
    """Carico di allenamento e prontezza giorno per giorno: carico (minuti × intensità), acuto (7 giorni),
    cronico (media settimanale di 4 settimane), rapporto acuto/cronico (0,8-1,3 ottimale, >1,5 rischio),
    prontezza 0-100 da HRV, FC a riposo e sonno rispetto alla propria media, e gli avvisi attivi.
    Usalo per decidere se spingere, mantenere o fare scarico."""
    out = insights.load_and_readiness(session, a.days)
    out["series"] = [{k: v for k, v in s.items() if v is not None} for s in out["series"]]
    return out


class GoalDaysIn(BaseModel):
    days: int = Field(7, ge=1, le=60)


@tool("read")
def nutrition_goals(session: Session, a: GoalDaysIn):
    """Obiettivi nutrizionali (kcal, proteine anche in g/kg, carboidrati, grassi, fibre) e quanto sono stati
    raggiunti negli ultimi giorni, con l'avviso sulle proteine basse nei giorni di palestra."""
    return insights.goal_progress(session, a.days)


def _preview_goals(session, a: insights.Goals, emit) -> Preview:
    data = a.model_dump(exclude_none=True)
    goal = data.pop("goal")
    labels = {"target_rate_pct": "Variazione di peso (% a settimana)", "calories": "Calorie", "protein_g": "Proteine (g)",
              "protein_g_per_kg": "Proteine (g/kg)", "carbs_g": "Carboidrati (g)", "fat_g": "Grassi (g)", "fiber_g": "Fibre (g)"}
    return Preview(title="Imposta gli obiettivi nutrizionali",
                   details=[f"Obiettivo: {insights.GOAL_TYPES[goal]}"] + [f"{labels[k]}: {v:g}" for k, v in data.items()]
                   + ([] if _all_set(data) else ["Gli altri macro si dividono le kcal che avanzano, nella proporzione della dieta sana"]))


def _all_set(data: dict) -> bool:
    return all(k in data for k in ("calories", "carbs_g", "fat_g", "fiber_g")) and         ("protein_g" in data or "protein_g_per_kg" in data)


@tool("write", preview=_preview_goals)
def set_nutrition_goals(session: Session, a: insights.Goals, frozen: dict):
    """Imposta gli obiettivi nutrizionali giornalieri e l'obiettivo di peso (goal: healthy = dieta sana, il default;
    cut, maintain, bulk; con target_rate_pct facoltativo). I campi non indicati tornano ai valori della dieta sana
    (2000 kcal, proteine 50 g, carboidrati 260 g, grassi 70 g, fibre 25 g); se indichi calorie o alcuni macro, quelli
    non indicati si dividono le kcal che avanzano, così la somma dei macro torna alle calorie).
    Per le proteine puoi dare protein_g oppure protein_g_per_kg (calcolato sul peso più recente)."""
    before = insights.get_goals(session)["goals"]
    return WriteResult(insights.save_goals(session, a), {"kind": "restore_goals", "goals": before})


UNDO["restore_goals"] = lambda s, u: insights.save_goals(s, insights.Goals.model_validate(u["goals"]))
