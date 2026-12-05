"""Tables for sleep, health metrics and Samsung Health raw data. Datetimes in naive UTC."""
from pydantic import NaiveDatetime
from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from ..models import utcnow


class SleepSession(SQLModel, table=True):
    """A sleep period (night or nap)."""
    id: int | None = Field(default=None, primary_key=True)
    start_time: NaiveDatetime = Field(index=True)
    end_time: NaiveDatetime
    duration_min: float | None = None        # time actually slept
    efficiency: float | None = None          # %
    score: float | None = None               # Samsung score 0-100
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
    """A value of a metric (catalog in healthdata/catalog.py).

    For daily metrics (steps, calories...) ts is midnight of the LOCAL day written as UTC.
    """
    __table_args__ = (UniqueConstraint("metric", "ts", name="uq_metric_ts"),)
    id: int | None = Field(default=None, primary_key=True)
    metric: str
    ts: NaiveDatetime
    value: float
    source: str = "samsung_export"


class RawRecord(SQLModel, table=True):
    """A row of a Samsung Health dataset as it is (JSON), so no column is lost."""
    __table_args__ = (UniqueConstraint("dataset", "external_id", name="uq_raw_dataset_id"),
                      Index("ix_raw_dataset_start", "dataset", "start_time"))
    id: int | None = Field(default=None, primary_key=True)
    dataset: str
    external_id: str
    start_time: NaiveDatetime | None = None
    data: str                                # JSON of the non-empty columns
