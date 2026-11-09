from datetime import datetime, timezone

from . import config


def iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(config.LOCAL_TZ)


def to_utc_naive(dt: datetime) -> datetime:
    """Datetime senza fuso = ora locale (LOCAL_TZ); il risultato è UTC naive come nel DB."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.LOCAL_TZ)
    return dt.astimezone(timezone.utc).replace(tzinfo=None)
