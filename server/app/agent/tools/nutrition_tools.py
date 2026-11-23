"""Tool di lettura per le analisi dell'alimentazione (pagina Pasti → Analisi)."""
from typing import Literal

from pydantic import BaseModel, Field
from sqlmodel import Session

from ...food import stats
from .registry import tool


class TrendsIn(BaseModel):
    period: Literal["week", "month"] = "week"
    n: int = Field(12, ge=2, le=36, description="Quanti periodi, fino a quello in corso")


@tool("read")
def nutrition_trends(session: Session, a: TrendsIn):
    """Andamento di calorie, proteine, carboidrati, grassi e fibre: media giornaliera per settimana o mese (sui
    soli giorni registrati), con le kcal per tipo di pasto e gli obiettivi. Include anche il riepilogo degli
    ultimi 7 o 30 giorni contro l'obiettivo e contro il periodo precedente."""
    return {"trends": stats.trends(session, a.period, a.n), "summary": stats.summary(session, a.period)}


class TopIn(BaseModel):
    days: int = Field(90, ge=7, le=730)
    by: Literal["food", "meal"] = Field("food", description="food = alimenti, meal = pasti interi")
    limit: int = Field(15, ge=1, le=50)


@tool("read")
def top_foods(session: Session, a: TopIn):
    """Alimenti o pasti più frequenti negli ultimi giorni (quante volte, grammi e kcal)."""
    return stats.top(session, a.days, a.by, a.limit)


class SuppIn(BaseModel):
    days: int = Field(56, ge=7, le=365)


@tool("read")
def supplement_adherence(session: Session, a: SuppIn):
    """Integratori presi negli ultimi giorni: in quali giorni, dose media e costanza (giorni presi / giorni dal
    primo della finestra)."""
    return stats.supplements(session, a.days)


class ScoreIn(BaseModel):
    weeks: int = Field(8, ge=1, le=52)


@tool("read")
def nutrition_score(session: Session, a: ScoreIn):
    """Punteggio settimanale dell'alimentazione (0-100) = metà qualità della dieta (verdura, frutta, legumi e
    frutta secca, cereali integrali, fibre, pesce, carne rossa e lavorata, dolci e bevande zuccherate, alcol,
    distribuzione dei macro; per 1000 kcal come l'HEI) e metà obiettivo (calorie, proteine in g/kg, andamento
    del peso, costanza; secondo dieta sana, dimagrire, mantenere o massa). Per ogni componente: valore, obiettivo e punti.
    Servono almeno 4 giorni registrati nella settimana."""
    from ...food import score
    return score.weekly(session, a.weeks)
