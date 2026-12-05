"""Read tools for sleep, health metrics and raw data."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field
from sqlmodel import Session

from ...healthdata import service
from .read import NoArgs
from .registry import tool


class SleepDaysIn(BaseModel):
    days: int = Field(14, ge=1, le=120, description="Quante notti, fino a oggi incluso")


@tool("read")
def sleep_summary(session: Session, args: SleepDaysIn):
    """Sleep night by night (date = wake-up day): duration in minutes, time fallen asleep and
    woken up, minutes per stage (deep, light, REM, awake), score, naps. Includes the averages of the
    last 7 and 30 nights and schedule regularity (deviation in minutes: lower = more regular)."""
    return service.sleep_summary(session, args.days)


class SleepRangeIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno (di risveglio) incluso, YYYY-MM-DD")
    end: date | None = Field(None, description="Ultimo giorno incluso, YYYY-MM-DD")
    include_naps: bool = True
    limit: int = Field(60, ge=1, le=400)


@tool("read")
def list_sleep(session: Session, args: SleepRangeIn):
    """List of single sleeps (nights and naps) in a range, with times, duration, stages and score."""
    rows = service.list_sleep(session, args.start, args.end, args.include_naps, args.limit)
    return {"count": len(rows), "sleep": rows}


@tool("read")
def list_metrics(session: Session, args: NoArgs):
    """Available health metrics (heart rate, HRV, steps, weight, energy score...) with unit,
    number of values, date range and last value. Use it to know which names to pass to metric_series."""
    return {"metrics": service.metrics_overview(session)}


class SeriesIn(BaseModel):
    metric: str = Field(description="Nome della metrica, da list_metrics (es. heart_rate, resting_hr, steps, hrv_rmssd)")
    start: date | None = Field(None, description="Primo giorno locale incluso. Default: 30 giorni fa")
    end: date | None = Field(None, description="Ultimo giorno locale incluso. Default: oggi")
    aggregate: Literal["auto", "day", "hour", "raw"] = Field(
        "day", description="day = un valore per giorno; hour = per ora; raw = valori originali (solo intervalli brevi)")
    fn: Literal["avg", "sum", "max", "min", "last"] | None = Field(
        None, description="Come aggregare. Default: quella naturale della metrica (media per la FC, somma per i passi)")


@tool("read")
def metric_series(session: Session, args: SeriesIn):
    """Series of a health metric over a range of days, aggregated by day or by hour, with min,
    max and average of the range."""
    out = service.metric_series(session, args.metric, args.start, args.end, args.aggregate, args.fn)
    if len(out["points"]) > 400:
        out["points"] = out["points"][-400:]
        out["truncated"] = "Solo gli ultimi 400 punti: restringi l'intervallo o aggrega per giorno"
    return out


@tool("read", simple=False)
def list_raw_datasets(session: Session, args: NoArgs):
    """Raw datasets imported from Samsung Health (rawrecord table), with the row count. Rows are
    read with query_sql: the data column contains the original JSON (use json_extract)."""
    return {"datasets": service.raw_datasets(session)}
