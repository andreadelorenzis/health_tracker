from datetime import datetime, timezone

from pydantic import NaiveDatetime
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Run(SQLModel, table=True):
    """Una corsa. I datetime sono salvati in UTC (naive)."""
    id: int | None = Field(default=None, primary_key=True)
    start_time: NaiveDatetime = Field(index=True)
    end_time: NaiveDatetime
    exercise_type: str = "running"          # running | treadmill
    title: str | None = None
    distance_m: float | None = None
    duration_s: float | None = None
    calories: float | None = None
    elevation_gain_m: float | None = None
    steps: int | None = None
    avg_hr: float | None = None
    max_hr: float | None = None
    avg_cadence: float | None = None        # passi/min
    has_route: bool = False
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class RunSource(SQLModel, table=True):
    """Collega un id esterno (Health Connect / Samsung) alla corsa: permette l'upsert e la dedup."""
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    source: str                              # health_connect | samsung_export
    external_id: str = Field(unique=True, index=True)
    received_at: NaiveDatetime = Field(default_factory=utcnow)


class HrSample(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    ts: NaiveDatetime
    bpm: int


class SpeedSample(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    ts: NaiveDatetime
    mps: float


class RoutePoint(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    ts: NaiveDatetime
    lat: float
    lon: float
    alt: float | None = None


class BestEffort(SQLModel, table=True):
    """Miglior tempo su una distanza dentro una corsa (precalcolato all'ingest)."""
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="run.id", index=True, ondelete="CASCADE")
    distance_m: int = Field(index=True)
    time_s: float
    estimated: bool = False                  # True = stimato dal passo medio (niente stream)
