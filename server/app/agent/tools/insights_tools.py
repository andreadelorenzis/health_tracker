"""Tools for load, readiness and nutrition goals."""
from pydantic import BaseModel, Field
from sqlmodel import Session

from ... import insights
from .registry import Preview, WriteResult, tool
from .write import UNDO


class LoadIn(BaseModel):
    days: int = Field(28, ge=14, le=120, description="Quanti giorni di serie restituire")


@tool("read")
def training_load(session: Session, a: LoadIn):
    """Training load and readiness day by day: load (minutes × intensity), acute (7 days),
    chronic (weekly average over 4 weeks), acute/chronic ratio (0.8-1.3 optimal, >1.5 risk),
    readiness 0-100 from HRV, resting HR and sleep relative to your own average, and the active alerts.
    Use it to decide whether to push, maintain or deload."""
    out = insights.load_and_readiness(session, a.days)
    out["series"] = [{k: v for k, v in s.items() if v is not None} for s in out["series"]]
    return out


class GoalDaysIn(BaseModel):
    days: int = Field(7, ge=1, le=60)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def nutrition_goals(session: Session, a: GoalDaysIn):
    """Nutrition goals (kcal, protein also in g/kg, carbs, fat, fiber) and how well they were
    met in the last days, with the alert on low protein on gym days."""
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


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("write", preview=_preview_goals)
def set_nutrition_goals(session: Session, a: insights.Goals, frozen: dict):
    """Sets the daily nutrition goals and the weight goal (goal: healthy = healthy diet, the default;
    cut, maintain, bulk; with optional target_rate_pct). Fields not given go back to the healthy-diet values
    (2000 kcal, protein 50 g, carbs 260 g, fat 70 g, fiber 25 g); if you give calories or some macros, those
    not given share the kcal left over, so the sum of the macros matches the calories).
    For protein you can give protein_g or protein_g_per_kg (computed on the most recent weight)."""
    before = insights.get_goals(session)["goals"]
    return WriteResult(insights.save_goals(session, a), {"kind": "restore_goals", "goals": before})


UNDO["restore_goals"] = lambda s, u: insights.save_goals(s, insights.Goals.model_validate(u["goals"]))
