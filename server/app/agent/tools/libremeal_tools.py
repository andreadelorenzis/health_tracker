"""Nutrition tools, read from LibreMeal (app/libremeal.py): meals, daily totals against the goals, trends,
diet score, frequent foods and supplements. Only for the in-app assistant and the coach: Claude and the other
MCP clients use LibreMeal's own MCP server (mcp_server.py leaves these out)."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field
from sqlmodel import Session

from ... import libremeal
from .registry import tool

ITEM_KEYS = ("name", "brand", "amount", "unit", "amount_g", "calories", "protein", "carbs", "fat", "fiber", "kind",
             "food_group")


class DaysIn(BaseModel):
    days: int = Field(7, ge=1, le=60, description="Quanti giorni, fino a oggi compreso")


@tool("read")
def libremeal_nutrition(session: Session, a: DaysIn):
    """Daily nutrition from LibreMeal, where the user logs the meals: for each day kcal, protein, carbs, fat and
    fiber eaten and the percentage of the daily targets, plus the goals (goal: healthy, lose, maintain, gain) and
    the targets. Days with meals=0 have nothing logged. Use it for "how am I eating" and to compare with training."""
    return libremeal.get("/api/food/goals", days=a.days)


class MealsIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno (locale); vuoto = oggi")
    end: date | None = Field(None, description="Ultimo giorno (locale) compreso; vuoto = uguale a start")


@tool("read")
def libremeal_meals(session: Session, a: MealsIn):
    """The meals logged in LibreMeal in a range of days (at most 31), with their foods and supplements: local time,
    meal type, and for each item name, brand, amount, grams and nutrients."""
    start = a.start or date.today()
    end = a.end or start
    if (end - start).days > 31:
        end = start.fromordinal(start.toordinal() + 31)
    meals = libremeal.get("/api/meals", start=start.isoformat(), end=end.isoformat(), limit=300)["meals"]
    return {"meals": [{"id": m["id"], "local_time": m.get("local_time"), "meal_type": m.get("meal_type"),
                       "items": [{k: i[k] for k in ITEM_KEYS if i.get(k) is not None} for i in m.get("items", [])]}
                      for m in meals]}


class TrendsIn(BaseModel):
    period: Literal["week", "month"] = "week"
    n: int = Field(8, ge=2, le=36, description="Quanti periodi, l'ultimo è quello in corso")


@tool("read")
def libremeal_trends(session: Session, a: TrendsIn):
    """Average kcal and macros per day, week by week or month by month, from LibreMeal, with the days logged and
    the kcal of each meal type. Use it for progress over time."""
    return libremeal.get("/api/food/stats/trends", period=a.period, n=a.n)


class ScoreIn(BaseModel):
    weeks: int = Field(4, ge=1, le=52)


@tool("read")
def libremeal_score(session: Session, a: ScoreIn):
    """LibreMeal's weekly diet score (0-100) with its components (vegetables, fruit, legumes, whole grains,
    protein, ultra-processed, etc.), week by week. Weeks with too few days logged have no score."""
    return libremeal.get("/api/food/score", weeks=a.weeks)


class TopIn(BaseModel):
    days: int = Field(30, ge=7, le=730)
    by: Literal["food", "meal"] = "food"


@tool("read", simple=False)
def libremeal_top_foods(session: Session, a: TopIn):
    """The foods (by="food") or whole meals (by="meal") eaten most often in the last days, from LibreMeal."""
    return libremeal.get("/api/food/stats/top", days=a.days, by=a.by, limit=15)


class SuppIn(BaseModel):
    days: int = Field(28, ge=7, le=365)


@tool("read", simple=False)
def libremeal_supplements(session: Session, a: SuppIn):
    """Supplements logged in LibreMeal: how many days each was taken in the period and the usual dose."""
    return libremeal.get("/api/food/stats/supplements", days=a.days)
