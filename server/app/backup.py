"""Backup automatico del database SQLite.

Ogni giorno a mezzanotte (o appena il server si riaccende, se a mezzanotte era spento) una copia consistente
con la backup API di SQLite in data/backups/. Se quel giorno c'è già un backup manuale, vale quello (la rotazione
tiene comunque un solo backup al giorno); il "prima del ripristino" invece non conta. Si tengono gli ultimi 7 giornalieri e uno per settimana per 4 settimane.
Il ripristino fa prima un backup dello stato attuale, poi copia il backup scelto nel database.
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
# nome: health-AAAAMMGG-HHMMSS[-etichetta].db; l'etichetta può avere trattini ("prima-del-ripristino")
NAME = re.compile(r"^health-(\d{8})-(\d{6})(?:-([a-z]+(?:-[a-z]+)*))?\.db$")
SAFETY = "prima-del-ripristino"          # stato prima dell'ultimo ripristino: se ne tiene uno solo
_lock = threading.Lock()


MARKER = "HEALTH_BACKUPS"


def backup_dir() -> Path:
    """Cartella dei backup. Se BACKUP_DIR è impostata deve contenere il file HEALTH_BACKUPS, creato una volta
    sul disco dei backup: se manca, il disco probabilmente non è montato (Docker avrebbe creato una cartella vuota
    sul disco principale), quindi si ripiega su data/backups e lo si segnala."""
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
        while True:                              # due backup nello stesso secondo non si sovrascrivono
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
            target.unlink(missing_ok=True)       # un backup fallito non deve restare come file vuoto (conterebbe come fatto)
            raise
        if rotate_after:
            rotate()
        return info(target)


def _meta(p: Path) -> Path:
    """File accanto al backup "prima del ripristino": quando è stato fatto il ripristino e da quale backup."""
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
    """Tiene l'ultimo backup di ognuno degli ultimi 7 giorni, l'ultimo di ognuna delle 4 settimane precedenti
    e solo l'ultimo "prima del ripristino" (lo stato prima dell'ultimo ripristino: conto a parte, così un
    backup della stessa giornata non lo cancella). I backup manuali contano come quelli giornalieri."""
    def newest_first(p: Path):
        m = NAME.match(p.name)
        return (m.group(1), m.group(2), bool(m.group(3)))   # stesso secondo: vince quello con etichetta (manuale)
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
    # la rotazione va fatta dopo: se si sta ripristinando proprio il vecchio "prima del ripristino",
    # cancellarlo adesso toglierebbe il file da copiare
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
    get_engine().dispose()                       # le connessioni aperte rileggono il database ripristinato
    src_info = info(src_path)
    _meta(backup_dir() / safety["name"]).write_text(json.dumps({
        "restored_at": datetime.now(config.LOCAL_TZ).replace(tzinfo=None).isoformat(timespec="seconds"),
        "restored_from": name, "restored_from_created": src_info["created"],
    }), encoding="utf-8")
    rotate()
    return {"restored": name, "safety_backup": safety["name"]}


def has_daily_backup(day: str) -> bool:
    """C'è già il backup del giorno `day` (YYYYMMDD), automatico o manuale? Il "prima del ripristino" non conta."""
    for p in backup_dir().glob(f"health-{day}-*.db"):
        m = NAME.match(p.name)
        if m and m.group(3) != SAFETY:
            return True
    return False


def maybe_backup(now: datetime | None = None) -> dict | None:
    """Il backup del giorno, se manca: dalla mezzanotte in poi, al primo controllo utile."""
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
        time.sleep(30)                         # lascia finire l'avvio
        while True:
            # controllo ogni minuto: il backup parte entro un minuto dalla mezzanotte, e anche dopo uno
            # standby del PC (un unico sleep fino a mezzanotte salterebbe il giorno se l'orologio va avanti)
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
