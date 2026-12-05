from datetime import datetime, timezone

from . import config


def iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(config.LOCAL_TZ)


def to_utc_naive(dt: datetime) -> datetime:
    """Datetime without timezone = local time (LOCAL_TZ); the result is naive UTC as in the DB."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.LOCAL_TZ)
    return dt.astimezone(timezone.utc).replace(tzinfo=None)
