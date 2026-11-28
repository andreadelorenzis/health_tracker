"""Import dello storico dall'export di Samsung Health (Impostazioni > Scarica dati personali).

Struttura tipica dell'export (ZIP o cartella estratta):
  samsunghealth_<utente>_<data>/
    com.samsung.shealth.exercise.<timestamp>.csv
    jsons/com.samsung.shealth.exercise/<x>/<datauuid>.com.samsung.health.exercise.live_data.json
    jsons/com.samsung.shealth.exercise/<x>/<datauuid>.com.samsung.health.exercise.location_data.json
    jsons/com.samsung.shealth.exercise/<x>/<datauuid>.additional_internal.json   (tecnica di corsa, tipi degli intervalli)
    jsons/com.samsung.shealth.exercise/<x>/<datauuid>.live_data_internal.json    (intervallo di ogni campione)
    jsons/com.samsung.shealth.exercise/<x>/<datauuid>.sensing_status.json        (soglie di FC dell'allenamento)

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

from ..ingest import DYNAMICS_KEYS, CadenceIn, DynamicsIn, HrIn, IntervalIn, RouteIn, RunIn, SpeedIn, upsert_run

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


def _load_raw(reader: ExportReader, uuid: str, kind: str):
    # ".live_data.json" non deve prendere anche "live_data_internal.json"
    names = reader.find(lambda n: uuid in n and n.endswith(f".{kind}.json"))
    if not names:
        return None
    try:
        return json.loads(reader.read(names[0]))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _load_json(reader: ExportReader, uuid: str, kind: str) -> list:
    data = _load_raw(reader, uuid, kind)
    return data if isinstance(data, list) else []


def _load_obj(reader: ExportReader, uuid: str, kind: str) -> dict:
    data = _load_raw(reader, uuid, kind)
    return data if isinstance(data, dict) else {}


# colonne del CSV -> metriche in più dell'attività
CSV_METRICS = {
    "vo2_max": "vo2_max", "sweat_loss": "sweat_loss_ml", "max_cadence": "max_cadence", "max_speed": "max_speed_mps",
    "min_heart_rate": "min_hr", "altitude_loss": "altitude_loss_m", "max_altitude": "max_altitude_m",
    "min_altitude": "min_altitude_m", "incline_distance": "incline_distance_m", "decline_distance": "decline_distance_m",
    "mean_power": "mean_power_w", "max_power": "max_power_w",
}
INVALID_SCORE = 3          # Myotest: campione senza misura (pausa, segnale assente)


def extra_metrics(row: dict, sensing: dict) -> dict:
    out = {key: v for col, key in CSV_METRICS.items() if (v := _num(row.get(col))) is not None and v != 0}
    hr = sensing.get("heart_rate") or {}
    if hr.get("is_valid"):
        for src, key in (("at", "aerobic_threshold_bpm"), ("ant", "anaerobic_threshold_bpm"), ("rhr", "resting_hr_bpm")):
            if isinstance(hr.get(src), (int, float)) and hr[src] > 0:
                out[key] = float(hr[src])
    return out


def dynamics(additional: dict) -> dict:
    """Tecnica di corsa calcolata dall'orologio (servizio "Myotest" in additional_internal)."""
    out = {}
    for service in additional.get("data") or []:
        if service.get("service_name") != "Myotest":
            continue
        for m in service.get("advanced_metrics") or []:
            key = m.get("data_type")
            if key not in DYNAMICS_KEYS:
                continue
            samples = [(c["duration"] / 1000, float(c["value"]), c.get("score"))
                       for c in m.get("chart_data") or []
                       if isinstance(c.get("duration"), (int, float)) and isinstance(c.get("value"), (int, float))
                       and c.get("score") != INVALID_SCORE]
            if samples:
                out[key] = DynamicsIn(overall_score=m.get("overall_score"),
                                      score_ratio=m.get("score_ratio") or [], samples=samples)
    return out


# tipo di intervallo nel servizio "Interval Training" di additional_internal
INTERVAL_KINDS = {1: "work", 2: "recovery", 3: "extra"}


def intervals(additional: dict, internal: list, live: list) -> list[IntervalIn]:
    """Ripetute e recuperi esatti: live_data_internal dice a quale intervallo appartiene ogni campione,
    additional_internal il tipo di ogni intervallo, live_data la distanza percorsa campione per campione."""
    kinds = {}
    for service in additional.get("data") or []:
        if service.get("service_name") == "Interval Training":
            kinds = {i.get("interval"): INTERVAL_KINDS.get(i.get("interval_type"), "extra")
                     for i in service.get("intervals") or []}
    if not kinds:
        return []
    first: dict[int, float] = {}
    last_ms = None
    for e in internal:
        k, ms = e.get("interval"), e.get("start_time")
        if k in kinds and isinstance(ms, (int, float)):
            first[k] = min(first.get(k, ms), ms)
            last_ms = ms if last_ms is None else max(last_ms, ms)
    order = sorted(first, key=first.get)
    if not order:
        return []
    bounds = [first[k] for k in order] + [last_ms]           # ogni intervallo finisce dove inizia il successivo
    out = []
    for j, k in enumerate(order):
        a, b = bounds[j], max(bounds[j + 1], bounds[j])
        dist = sum(float(s.get("distance") or 0) for s in live
                   if isinstance(s.get("start_time"), (int, float)) and a <= s["start_time"] < b)
        out.append(IntervalIn(start=_ms(a), end=_ms(b), kind=kinds[k], distance_m=round(dist, 1)))
    return out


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

    hr, speed, cadence, route = [], [], [], []
    live = _load_json(reader, uuid, "com.samsung.health.exercise.live_data")
    for s in live:
        t = _ms(s.get("start_time"))
        if not t:
            continue
        if (b := s.get("heart_rate")) and 20 < float(b) < 260:
            hr.append(HrIn(t=t, bpm=int(float(b))))
        if (v := s.get("speed")) is not None and 0 <= float(v) < 15:
            speed.append(SpeedIn(t=t, mps=float(v)))
        if (c := s.get("cadence")) is not None and 0 < float(c) < 300:
            cadence.append(CadenceIn(t=t, spm=float(c)))
    for p in _load_json(reader, uuid, "com.samsung.health.exercise.location_data"):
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
        avg_cadence=_num(row.get("mean_cadence")) or None,
        hr=hr, speed=speed, cadence=cadence, route=route,
        extra_metrics=extra_metrics(row, _load_obj(reader, uuid, "sensing_status")),
        dynamics=dynamics(additional := _load_obj(reader, uuid, "additional_internal")),
        intervals=intervals(additional, _load_json(reader, uuid, "live_data_internal"), live),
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
