"""Tabelle per sonno, metriche di salute e dati grezzi di Samsung Health. Datetime in UTC naive."""
from pydantic import NaiveDatetime
from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from ..models import utcnow


class SleepSession(SQLModel, table=True):
    """Un periodo di sonno (notte o pisolino)."""
    id: int | None = Field(default=None, primary_key=True)
    start_time: NaiveDatetime = Field(index=True)
    end_time: NaiveDatetime
    duration_min: float | None = None        # tempo effettivamente dormito
    efficiency: float | None = None          # %
    score: float | None = None               # punteggio Samsung 0-100
    is_nap: bool = False
    awake_min: float = 0
    light_min: float = 0
    deep_min: float = 0
    rem_min: float = 0
    mental_recovery: float | None = None
    physical_recovery: float | None = None
    cycles: int | None = None
    source: str = "samsung_export"
    external_id: str = Field(unique=True, index=True)
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class SleepStage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="sleepsession.id", index=True, ondelete="CASCADE")
    start_time: NaiveDatetime
    end_time: NaiveDatetime
    stage: str                               # awake | light | deep | rem


class Metric(SQLModel, table=True):
    """Un valore di una metrica (catalogo in healthdata/catalog.py).

    Per le metriche giornaliere (passi, calorie...) ts è la mezzanotte del giorno LOCALE scritta come UTC.
    """
    __table_args__ = (UniqueConstraint("metric", "ts", name="uq_metric_ts"),)
    id: int | None = Field(default=None, primary_key=True)
    metric: str
    ts: NaiveDatetime
    value: float
    source: str = "samsung_export"


class RawRecord(SQLModel, table=True):
    """Una riga di un dataset di Samsung Health così com'è (JSON), per non perdere nessuna colonna."""
    __table_args__ = (UniqueConstraint("dataset", "external_id", name="uq_raw_dataset_id"),
                      Index("ix_raw_dataset_start", "dataset", "start_time"))
    id: int | None = Field(default=None, primary_key=True)
    dataset: str
    external_id: str
    start_time: NaiveDatetime | None = None
    data: str                                # JSON delle colonne non vuote
