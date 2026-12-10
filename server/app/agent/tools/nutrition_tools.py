"""Read tools for nutrition analysis (Meals page → Analysis)."""
from typing import Literal

from pydantic import BaseModel, Field
from sqlmodel import Session

from ...food import stats
from .registry import tool


class TrendsIn(BaseModel):
    period: Literal["week", "month"] = "week"
    n: int = Field(12, ge=2, le=36, description="Quanti periodi, fino a quello in corso")


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def nutrition_trends(session: Session, a: TrendsIn):
    """Trend of calories, protein, carbs, fat and fiber: daily average per week or month (over
    logged days only), with kcal per meal type and the goals. Also includes the summary of the
    last 7 or 30 days against the goal and against the previous period."""
    return {"trends": stats.trends(session, a.period, a.n), "summary": stats.summary(session, a.period)}


class TopIn(BaseModel):
    days: int = Field(90, ge=7, le=730)
    by: Literal["food", "meal"] = Field("food", description="food = alimenti, meal = pasti interi")
    limit: int = Field(15, ge=1, le=50)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def top_foods(session: Session, a: TopIn):
    """Most frequent foods or meals in the last days (how many times, grams and kcal)."""
    return stats.top(session, a.days, a.by, a.limit)


class SuppIn(BaseModel):
    days: int = Field(56, ge=7, le=365)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def supplement_adherence(session: Session, a: SuppIn):
    """Supplements taken in the last days: on which days, average dose and consistency (days taken / days since
    the start of the window)."""
    return stats.supplements(session, a.days)


class ScoreIn(BaseModel):
    weeks: int = Field(8, ge=1, le=52)


# meals moved to LibreMeal: not registered, so the assistant and the MCP do not see it
# @tool("read")
def nutrition_score(session: Session, a: ScoreIn):
    """Weekly nutrition score (0-100) = half diet quality (vegetables, fruit, legumes and
    nuts, whole grains, fiber, fish, red and processed meat, sweets and sugary drinks, alcohol,
    macro distribution; per 1000 kcal like the HEI) and half goal (calories, protein in g/kg, weight
    trend, consistency; according to healthy diet, cut, maintain or bulk). For each component: value, target and points.
    At least 4 logged days in the week are needed."""
    from ...food import score
    return score.weekly(session, a.weeks)
