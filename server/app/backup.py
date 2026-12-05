"""Automatic backup of the SQLite database.

Every day at midnight (or as soon as the server comes back on, if it was off at midnight) a consistent copy
with the SQLite backup API in data/backups/. If that day already has a manual backup, that one counts (rotation
still keeps a single backup per day); the "before restore" one does not count. The last 7 daily ones and one per week for 4 weeks are kept.
A restore first backs up the current state, then copies the chosen backup into the database.
"""
import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends

from . import config
from .deps import require_dashboard
from .errors import NotFound, ServiceError

router = APIRouter(prefix="/api/backups", dependencies=[Depends(require_dashboard)])
# name: health-YYYYMMDD-HHMMSS[-label].db; the label can contain dashes ("prima-del-ripristino")
NAME = re.compile(r"^health-(\d{8})-(\d{6})(?:-([a-z]+(?:-[a-z]+)*))?\.db$")
SAFETY = "prima-del-ripristino"          # state before the last restore: only one is kept
_lock = threading.Lock()


MARKER = "HEALTH_BACKUPS"


def backup_dir() -> Path:
    """Backup folder. If BACKUP_DIR is set it must contain the HEALTH_BACKUPS file, created once
    on the backup disk: if missing, the disk is probably not mounted (Docker would have created an empty folder
    on the main disk), so it falls back to data/backups and reports it."""
    if config.BACKUP_DIR:
        d = Path(config.BACKUP_DIR)
        if (d / MARKER).exists():
            return d
    d = config.DATA_DIR / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def backup_warning() -> str | None:
    if config.BACKUP_DIR and not (Path(config.BACKUP_DIR) / MARKER).exists():
        return (f"La cartella dei backup {config.BACKUP_DIR} non contiene il file {MARKER}: il disco non è montato o "
                "non è stato preparato. I backup vanno in data/backups, sullo stesso disco del database.")
    return None


def _db_path() -> Path:
    if not config.DB_URL.startswith("sqlite:///"):
        raise ServiceError("Il backup funziona solo con SQLite")
    return Path(config.DB_URL.removeprefix("sqlite:///"))


def make_backup(tag: str = "", rotate_after: bool = True) -> dict:
    with _lock:
        now = datetime.now(config.LOCAL_TZ)
        while True:                              # two backups in the same second do not overwrite each other
            target = backup_dir() / f"health-{now:%Y%m%d-%H%M%S}{'-' + tag if tag else ''}.db"
            if not target.exists():
                break
            now += timedelta(seconds=1)
        try:
            src = sqlite3.connect(_db_path())
            dst = sqlite3.connect(target)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
        except Exception:
            target.unlink(missing_ok=True)       # a failed backup must not remain as an empty file (it would count as done)
            raise
        if rotate_after:
            rotate()
        return info(target)


def _meta(p: Path) -> Path:
    """File next to the "before restore" backup: when the restore was done and from which backup."""
    return p.with_name(p.name + ".json")


def info(p: Path) -> dict:
    m = NAME.match(p.name)
    when = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S") if m else None
    out = {"name": p.name, "size": p.stat().st_size, "created": when.isoformat() if when else None}
    if _meta(p).exists():
        try:
            out["restore"] = json.loads(_meta(p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return out


def _remove(p: Path):
    p.unlink(missing_ok=True)
    _meta(p).unlink(missing_ok=True)


def list_backups() -> list[dict]:
    return [info(p) for p in sorted(backup_dir().glob("health-*.db"), reverse=True) if NAME.match(p.name)]


def rotate(keep_daily: int = 7, keep_weekly: int = 4):
    """Keeps the last backup of each of the last 7 days, the last one of each of the 4 previous weeks
    and only the last "before restore" (the state before the last restore: counted separately, so a
    backup of the same day does not delete it). Manual backups count as daily ones."""
    def newest_first(p: Path):
        m = NAME.match(p.name)
        return (m.group(1), m.group(2), bool(m.group(3)))   # same second: the one with a label (manual) wins
    every = sorted((p for p in backup_dir().glob("health-*.db") if NAME.match(p.name)), key=newest_first, reverse=True)
    safety = [p for p in every if NAME.match(p.name).group(3) == SAFETY]
    for p in safety[1:]:
        _remove(p)
    files = [p for p in every if NAME.match(p.name).group(3) != SAFETY]
    keep, days, weeks = set(), [], []
    for p in files:
        d = datetime.strptime(NAME.match(p.name).group(1), "%Y%m%d").date()
        if d not in days and len(days) < keep_daily:
            days.append(d); keep.add(p)
        elif d not in days:
            wk = d.isocalendar()[:2]
            if wk not in weeks and len(weeks) < keep_weekly:
                weeks.append(wk); keep.add(p)
    for p in files:
        if p not in keep:
            _remove(p)


def restore(name: str) -> dict:
    if not NAME.match(name):
        raise NotFound("Backup non trovato")
    src_path = backup_dir() / name
    if not src_path.exists():
        raise NotFound("Backup non trovato")
    # rotation must happen afterwards: if the old "before restore" is the very one being restored,
    # deleting it now would remove the file to copy
    safety = make_backup(SAFETY, rotate_after=False)
    with _lock:
        src = sqlite3.connect(src_path)
        dst = sqlite3.connect(_db_path())
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    from .db import get_engine
    get_engine().dispose()                       # open connections re-read the restored database
    src_info = info(src_path)
    _meta(backup_dir() / safety["name"]).write_text(json.dumps({
        "restored_at": datetime.now(config.LOCAL_TZ).replace(tzinfo=None).isoformat(timespec="seconds"),
        "restored_from": name, "restored_from_created": src_info["created"],
    }), encoding="utf-8")
    rotate()
    return {"restored": name, "safety_backup": safety["name"]}


def has_daily_backup(day: str) -> bool:
    """Is there already a backup for day `day` (YYYYMMDD), automatic or manual? The "before restore" does not count."""
    for p in backup_dir().glob(f"health-{day}-*.db"):
        m = NAME.match(p.name)
        if m and m.group(3) != SAFETY:
            return True
    return False


def maybe_backup(now: datetime | None = None) -> dict | None:
    """The day's backup, if missing: from midnight on, at the first useful check."""
    now = now or datetime.now(config.LOCAL_TZ)
    if has_daily_backup(now.strftime("%Y%m%d")):
        return None
    return make_backup()


_started = False


def start_scheduler():
    global _started
    if _started or not config.BACKUP_AUTO:
        return
    _started = True

    def worker():
        time.sleep(30)                         # let startup finish
        while True:
            # check every minute: the backup starts within a minute of midnight, even after a
            # PC standby (a single sleep until midnight would skip the day if the clock jumps ahead)
            wait = 60
            try:
                if b := maybe_backup():
                    print(f"[backup] creato {b['name']}", flush=True)
            except Exception as e:
                print(f"[backup] non riuscito, riprovo tra 10 minuti: {e}", flush=True)
                wait = 600
            time.sleep(wait)

    threading.Thread(target=worker, daemon=True, name="backup").start()


@router.get("")
def backups():
    return {"backups": list_backups(), "dir": str(backup_dir()), "warning": backup_warning()}


@router.post("")
def backup_now():
    return make_backup("manuale")


@router.post("/{name}/restore")
def restore_api(name: str):
    return restore(name)
