"""Import dello storico dall'export di Samsung Health (Impostazioni > Scarica dati personali).

Struttura tipica dell'export (ZIP o cartella estratta):
  samsunghealth_<utente>_<data>/
    com.samsung.shealth.exercise.<timestamp>.csv
    jsons/com.samsung.shealth.exercise/<x>/<datauuid>.com.samsung.health.exercise.live_data.json
    jsons/com.samsung.shealth.exercise/<x>/<datauuid>.com.samsung.health.exercise.location_data.json

Il CSV ha una prima riga di metadati, poi l'header. Le colonne possono avere il prefisso
"com.samsung.health.exercise." (lo togliamo). Gli orari sono in UTC.

Uso da CLI:  python -m app.importers.samsung_export /percorso/export.zip [--dry-run]
"""
import csv
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlmodel import Session

from ..ingest import HrIn, RouteIn, RunIn, SpeedIn, upsert_run

# exercise_type di Samsung Health -> tipo usato dal server (gli stessi nomi li manda l'app Android).
# Codici non elencati -> "other". 10001-10099 sono esercizi di forza (pesi, corpo libero).
SAMSUNG_TYPES = {
    0: "other",            # "Altro allenamento" / personalizzato
    1001: "walking",
    1002: "running",
    11007: "cycling",
    13001: "hiking",
    14001: "swimming",
    9002: "yoga",
    15005: "elliptical",
}
AUTO_SOURCE_TYPE = "4"     # source_type 4 = rilevato in automatico dall'orologio


def samsung_type(code: int) -> str:
    if code in SAMSUNG_TYPES:
        return SAMSUNG_TYPES[code]
    return "strength" if 10001 <= code <= 10099 else "other"

PREFIXES = ("com.samsung.health.exercise.", "com.samsung.shealth.exercise.")


class ExportReader:
    """Accesso uniforme a ZIP o cartella."""

    def __init__(self, path: Path):
        self.path = Path(path)
        if self.path.is_dir():
            self.names = [str(p.relative_to(self.path)) for p in self.path.rglob("*") if p.is_file()]
            self._zip = None
        else:
            self._zip = zipfile.ZipFile(self.path)
            self.names = self._zip.namelist()

    def read(self, name: str) -> bytes:
        if self._zip:
            return self._zip.read(name)
        return (self.path / name).read_bytes()

    def find(self, predicate):
        return [n for n in self.names if predicate(n)]


def _strip(col: str) -> str:
    for p in PREFIXES:
        if col.startswith(p):
            return col[len(p):]
    return col


def parse_exercise_csv(raw: bytes) -> list[dict]:
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    # salta la riga di metadati se presente (es. "com.samsung.shealth.exercise,6315004,3")
    if lines and "start_time" not in lines[0]:
        lines = lines[1:]
    reader = csv.reader(io.StringIO("\n".join(lines)))
    header = [_strip(h.strip()) for h in next(reader)]
    rows = []
    for vals in reader:
        if not any(v.strip() for v in vals):
            continue
        rows.append({h: (vals[i].strip() if i < len(vals) else "") for i, h in enumerate(header) if h})
    return rows


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _dt(v: str) -> datetime | None:
    if not v:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(v, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _ms(v) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(v) / 1000, tz=timezone.utc)
    except (TypeError, ValueError):
        return None


def _load_json(reader: ExportReader, uuid: str, kind: str):
    names = reader.find(lambda n: uuid in n and kind in n and n.endswith(".json"))
    if not names:
        return []
    try:
        data = json.loads(reader.read(names[0]))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return []
    return data if isinstance(data, list) else []


def row_to_run(reader: ExportReader, row: dict) -> RunIn | None:
    try:
        etype = int(float(row.get("exercise_type") or 0))
    except ValueError:
        return None
    uuid = row.get("datauuid")
    start, end = _dt(row.get("start_time")), _dt(row.get("end_time"))
    if not uuid or not start:
        return None
    duration_ms = _num(row.get("duration"))
    if not end and duration_ms:
        end = start + timedelta(milliseconds=duration_ms)
    if not end:
        return None

    hr, speed, route = [], [], []
    for s in _load_json(reader, uuid, "live_data"):
        t = _ms(s.get("start_time"))
        if not t:
            continue
        if (b := s.get("heart_rate")) and 20 < float(b) < 260:
            hr.append(HrIn(t=t, bpm=int(float(b))))
        if (v := s.get("speed")) is not None and 0 <= float(v) < 15:
            speed.append(SpeedIn(t=t, mps=float(v)))
    for p in _load_json(reader, uuid, "location_data"):
        t = _ms(p.get("start_time"))
        lat, lon = p.get("latitude"), p.get("longitude")
        if t and lat is not None and lon is not None and not (lat == 0 and lon == 0):
            route.append(RouteIn(t=t, lat=lat, lon=lon, alt=p.get("altitude")))

    return RunIn(
        external_id=f"samsung:{uuid}", source="samsung_export",
        start_time=start, end_time=end,
        exercise_type=samsung_type(etype),
        auto_detected=row.get("source_type") == AUTO_SOURCE_TYPE,
        title=row.get("title") or None,
        distance_m=_num(row.get("distance")),
        calories=_num(row.get("calorie")),
        elevation_gain_m=_num(row.get("altitude_gain")),
        duration_s=duration_ms / 1000 if duration_ms else None,
        avg_hr=_num(row.get("mean_heart_rate")) or None,
        max_hr=_num(row.get("max_heart_rate")) or None,
        steps=int(_num(row.get("count"))) if _num(row.get("count")) else None,
        hr=hr, speed=speed, route=route,
    )


def find_exercise_csvs(reader: ExportReader) -> list[str]:
    pat = re.compile(r"(^|/)com\.samsung\.shealth\.exercise\.\d+\.csv$")
    return [n for n in reader.names if pat.search(n)]


def read_runs(path: Path) -> list[RunIn]:
    reader = ExportReader(path)
    csvs = find_exercise_csvs(reader)
    if not csvs:
        raise ValueError("Nessun file com.samsung.shealth.exercise.*.csv trovato nell'export")
    runs = []
    for name in csvs:
        for row in parse_exercise_csv(reader.read(name)):
            r = row_to_run(reader, row)
            if r:
                runs.append(r)
    return runs


def _split_bad_merges(session: Session) -> int:
    """Elimina le attività in cui la vecchia dedup aveva fuso due sessioni diverse dello stesso export
    (es. una corsa annullata dopo 5 s e quella vera). L'import che segue le ricrea separate."""
    from sqlalchemy import func
    from sqlmodel import select
    from ..models import Run, RunSource
    bad = session.exec(select(RunSource.run_id).where(RunSource.source == "samsung_export")
                       .group_by(RunSource.run_id).having(func.count() > 1)).all()
    for run_id in bad:
        session.delete(session.get(Run, run_id))
    session.flush()
    return len(bad)


def import_export(session: Session, path: Path) -> dict:
    runs = read_runs(path)
    counts = {"found": len(runs), "created": 0, "updated": 0, "merged": 0}
    if fixed := _split_bad_merges(session):
        counts["split"] = fixed
    for r in runs:
        _, status = upsert_run(session, r)
        counts[status] += 1
    session.commit()
    # tutto il resto dell'export: sonno, metriche di salute e righe grezze
    from .samsung_data import import_health_data
    counts["health_data"] = import_health_data(session, ExportReader(path))
    return counts


def main(argv=None):
    import argparse
    from ..db import get_engine
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path, help="ZIP dell'export o cartella estratta")
    ap.add_argument("--dry-run", action="store_true", help="mostra cosa verrebbe importato")
    args = ap.parse_args(argv)
    if args.dry_run:
        runs = read_runs(args.path)
        from collections import Counter
        print(f"Trovate {len(runs)} attività: " +
              ", ".join(f"{t} {n}" for t, n in Counter(r.exercise_type for r in runs).most_common()))
        for r in runs[:20]:
            print(f"  {r.start_time:%Y-%m-%d %H:%M}  {(r.distance_m or 0)/1000:6.2f} km  "
                  f"hr={len(r.hr)} speed={len(r.speed)} gps={len(r.route)}")
        return
    with Session(get_engine()) as s:
        result = import_export(s, args.path)
    data = result.pop("health_data", {})
    print("Attività:", result)
    print("Sonno:", data.get("sleep"))
    print("Metriche (righe):", data.get("metrics"))
    print("Dataset grezzi (righe):", data.get("raw"))


if __name__ == "__main__":
    sys.exit(main())
