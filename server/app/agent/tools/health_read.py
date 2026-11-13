"""Tool di lettura per sonno, metriche di salute e dati grezzi."""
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
    """Sonno notte per notte (data = giorno del risveglio): durata in minuti, ora di addormentamento e di
    risveglio, minuti per fase (profondo, leggero, REM, sveglio), punteggio, pisolini. Include le medie delle
    ultime 7 e 30 notti e la regolarità degli orari (deviazione in minuti: più bassa = più regolare)."""
    return service.sleep_summary(session, args.days)


class SleepRangeIn(BaseModel):
    start: date | None = Field(None, description="Primo giorno (di risveglio) incluso, YYYY-MM-DD")
    end: date | None = Field(None, description="Ultimo giorno incluso, YYYY-MM-DD")
    include_naps: bool = True
    limit: int = Field(60, ge=1, le=400)


@tool("read")
def list_sleep(session: Session, args: SleepRangeIn):
    """Elenco dei singoli sonni (notti e pisolini) in un intervallo, con orari, durata, fasi e punteggio."""
    rows = service.list_sleep(session, args.start, args.end, args.include_naps, args.limit)
    return {"count": len(rows), "sleep": rows}


@tool("read")
def list_metrics(session: Session, args: NoArgs):
    """Metriche di salute disponibili (frequenza cardiaca, HRV, passi, peso, punteggio energia...) con unità,
    numero di valori, intervallo di date e ultimo valore. Usalo per sapere quali nomi passare a metric_series."""
    return {"metrics": service.metrics_overview(session)}


class SeriesIn(BaseModel):
    metric: str = Field(description="Nome della metrica, da list_metrics (es. heart_rate, steps, hrv_rmssd)")
    start: date | None = Field(None, description="Primo giorno locale incluso. Default: 30 giorni fa")
    end: date | None = Field(None, description="Ultimo giorno locale incluso. Default: oggi")
    aggregate: Literal["auto", "day", "hour", "raw"] = Field(
        "day", description="day = un valore per giorno; hour = per ora; raw = valori originali (solo intervalli brevi)")
    fn: Literal["avg", "sum", "max", "min", "last"] | None = Field(
        None, description="Come aggregare. Default: quella naturale della metrica (media per la FC, somma per i passi)")


@tool("read")
def metric_series(session: Session, args: SeriesIn):
    """Serie di una metrica di salute in un intervallo di giorni, aggregata per giorno o per ora, con minimo,
    massimo e media dell'intervallo."""
    out = service.metric_series(session, args.metric, args.start, args.end, args.aggregate, args.fn)
    if len(out["points"]) > 400:
        out["points"] = out["points"][-400:]
        out["truncated"] = "Solo gli ultimi 400 punti: restringi l'intervallo o aggrega per giorno"
    return out


@tool("read", simple=False)
def list_raw_datasets(session: Session, args: NoArgs):
    """Dataset grezzi importati da Samsung Health (tabella rawrecord), con il numero di righe. Le righe si
    leggono con query_sql: la colonna data contiene il JSON originale (usa json_extract)."""
    return {"datasets": service.raw_datasets(session)}
