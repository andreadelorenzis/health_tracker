"""Import di tutto il resto dell'export di Samsung Health: sonno, metriche e righe grezze.

- Sonno: sessioni e fasi (tabelle SleepSession / SleepStage).
- Metriche: i dataset conosciuti diventano serie nella tabella Metric (catalogo in healthdata/catalog.py);
  le serie fini arrivano dai file JSON "binning_data" collegati alle righe.
- Grezzi: ogni riga di ogni CSV finisce anche in RawRecord così com'è, per non perdere nessuna colonna.

Si può ripetere: le chiavi (id esterno, metrica + istante, dataset + id) evitano i doppioni.
"""
import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from .. import config
from ..healthdata import service
from ..healthdata.service import SleepIn, StageIn
from ..timeutil import to_utc_naive

SOURCE = "samsung_export"
CSV_NAME = re.compile(r"(?:^|[/\\])(com\.samsung\.s?health\.[A-Za-z0-9_.]+?)\.\d+\.csv$")
# niente dati di salute qui dentro; gli allenamenti li importa samsung_export.py
SKIP_RAW = {"com.samsung.shealth.preferences", "com.samsung.shealth.service_preferences",
            "com.samsung.shealth.badge", "com.samsung.shealth.social.service_status",
            "com.samsung.shealth.exercise"}
SLEEP_STAGES = {"40001": "awake", "40002": "light", "40003": "deep", "40004": "rem"}
DAY_MS = 60_000


def parse_csv(raw: bytes) -> list[dict]:
    """Righe di un CSV dell'export. Salta la riga di metadati e toglie i prefissi 'com.samsung...' dalle colonne."""
    lines = raw.decode("utf-8-sig", errors="replace").splitlines()
    if lines and re.match(r"^com\.samsung\.[\w.]+,\d+", lines[0]):
        lines = lines[1:]
    reader = csv.reader(io.StringIO("\n".join(lines)))
    try:
        header = [h.strip().rsplit(".", 1)[-1] if h.strip().startswith("com.samsung.") else h.strip()
                  for h in next(reader)]
    except StopIteration:
        return []
    rows = []
    for vals in reader:
        row = {h: vals[i].strip() for i, h in enumerate(header) if h and i < len(vals) and vals[i].strip()}
        if row:
            rows.append(row)
    return rows


def _num(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _dt(v) -> datetime | None:
    """Data dell'export (stringa UTC oppure millisecondi) -> UTC naive."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) or re.fullmatch(r"\d{11,}", str(v)):
        try:
            return datetime.fromtimestamp(float(v) / 1000, tz=timezone.utc).replace(tzinfo=None)
        except (ValueError, OSError, OverflowError):
            return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(v), fmt)
        except ValueError:
            pass
    return None


class _Collector:
    """Raccoglie i punti delle metriche, tenendo un solo valore per (metrica, istante)."""

    def __init__(self):
        self.points: dict[tuple[str, datetime], float] = {}

    def put(self, metric: str, ts: datetime | None, value, keep_max: bool = False, lo=None, hi=None):
        v = _num(value)
        if ts is None or v is None or (lo is not None and v < lo) or (hi is not None and v > hi):
            return
        key = (metric, ts)
        if keep_max and key in self.points:
            v = max(v, self.points[key])
        self.points[key] = v

    def rows(self) -> list[dict]:
        return [{"metric": m, "ts": ts, "value": v, "source": SOURCE} for (m, ts), v in self.points.items()]


def import_health_data(session: Session, reader) -> dict:
    """reader: ExportReader di samsung_export.py. Ritorna un riepilogo di cosa è stato importato."""
    csvs = {m.group(1): n for n in reader.names if (m := CSV_NAME.search(n))}
    json_index = {re.split(r"[/\\]", n)[-1]: n for n in reader.names if n.endswith(".json")}

    def rows_of(dataset: str) -> list[dict]:
        return parse_csv(reader.read(csvs[dataset])) if dataset in csvs else []

    def load(file_name: str | None):
        if not file_name or file_name not in json_index:
            return None
        try:
            return json.loads(reader.read(json_index[file_name]))
        except (ValueError, UnicodeDecodeError):
            return None

    c = _Collector()

    # --- cuore ---
    for r in rows_of("com.samsung.shealth.tracker.heart_rate"):
        bins = load(r.get("binning_data"))
        if isinstance(bins, list) and bins:
            for b in bins:
                c.put("heart_rate", _dt(b.get("start_time")), b.get("heart_rate"), lo=25, hi=250)
        else:
            c.put("heart_rate", _dt(r.get("start_time")), r.get("heart_rate"), lo=25, hi=250)
    for r in rows_of("com.samsung.health.hrv"):
        for b in load(r.get("binning_data")) or []:
            ts = _dt(b.get("start_time"))
            c.put("hrv_rmssd", ts, b.get("rmssd"), lo=1, hi=400)
            c.put("hrv_sdnn", ts, b.get("sdnn"), lo=1, hi=400)
    for r in rows_of("com.samsung.shealth.exercise.max_heart_rate"):
        c.put("exercise_max_hr", _dt(r.get("start_time")), r.get("max_heart_rate"), lo=60, hi=250)
    for r in rows_of("com.samsung.shealth.exercise.recovery_heart_rate"):
        chart = (load(r.get("heart_rate")) or {}).get("chart_data") or []
        hrs = [h for h in (_num(p.get("heart_rate")) for p in chart) if h]
        if len(hrs) >= 2:
            c.put("hr_recovery", _dt(r.get("start_time")), hrs[0] - min(hrs), lo=0, hi=150)

    # --- sonno e recupero ---
    for r in rows_of("com.samsung.health.respiratory_rate"):
        bins = [b for b in (load(r.get("binning_data")) or []) if _num(b.get("respiratory_rate"))]
        for b in bins:
            c.put("respiratory_rate", _dt(b.get("start_time")), b.get("respiratory_rate"), lo=4, hi=60)
        if not bins:
            c.put("respiratory_rate", _dt(r.get("start_time")), r.get("average"), lo=4, hi=60)
    for r in rows_of("com.samsung.shealth.vitality_score"):
        day = _dt(r.get("day_time"))
        c.put("energy_score", day, r.get("total_score"), lo=0, hi=100)
        c.put("energy_activity_score", day, r.get("activity_score"), lo=0, hi=100)
        c.put("energy_sleeping_hr_score", day, r.get("shr_score"), lo=0, hi=100)
        c.put("sleeping_hr", day, r.get("shr_value"), lo=25, hi=150)
        c.put("sleeping_hrv", day, r.get("shrv_value"), lo=1, hi=400)
    for r in rows_of("com.samsung.health.advanced_glycation_endproduct"):
        day = _dt(r.get("day_time"))
        c.put("ages_index", day and day.replace(hour=0, minute=0, second=0, microsecond=0), r.get("score"), lo=0)

    # --- attività (riepiloghi giornalieri: può esserci più di una riga per giorno, teniamo il massimo) ---
    for r in rows_of("com.samsung.shealth.activity.day_summary"):
        day = _dt(r.get("day_time"))
        c.put("steps", day, r.get("step_count"), True, lo=0)
        c.put("distance_day", day, r.get("distance"), True, lo=0)
        c.put("active_calories", day, r.get("calorie"), True, lo=0)
        c.put("floors", day, r.get("floor_count"), True, lo=0)
        c.put("activity_score", day, r.get("score"), True, lo=0)
        for col, metric in (("active_time", "active_time_min"), ("exercise_time", "exercise_time_min")):
            if (ms := _num(r.get(col))) is not None:
                c.put(metric, day, round(ms / DAY_MS, 1), True, lo=0)
    for r in rows_of("com.samsung.shealth.calories_burned.details"):
        c.put("rest_calories", _dt(r.get("day_time")), r.get("rest_calorie"), True, lo=0)
    for r in rows_of("com.samsung.shealth.tracker.floors_day_summary"):
        c.put("floors", _dt(r.get("day_time")), r.get("floor_count"), True, lo=0)
    for r in rows_of("com.samsung.shealth.step_daily_trend"):
        day = _dt(r.get("day_time"))
        if r.get("source_type") != "-2" or day is None:   # -2 = tutte le fonti combinate
            continue
        c.put("steps", day, r.get("count"), True, lo=0)
        midnight = day.replace(tzinfo=config.LOCAL_TZ)     # day_time è il giorno locale
        for i, b in enumerate(load(r.get("binning_data")) or []):
            if (n := _num(b.get("count"))) and n > 0:
                c.put("steps_10min", to_utc_naive(midnight + timedelta(minutes=10 * i)), n)
    for r in rows_of("com.samsung.health.movement"):
        for b in load(r.get("binning_data")) or []:
            c.put("movement", _dt(b.get("start_time")), b.get("activity_level"), lo=0)

    # --- corpo ---
    for r in rows_of("com.samsung.health.weight"):
        ts = _dt(r.get("start_time"))
        for col in ("weight", "height", "body_fat", "body_fat_mass", "skeletal_muscle_mass", "muscle_mass",
                    "fat_free_mass", "total_body_water", "bmi", "basal_metabolic_rate"):
            c.put(col, ts, r.get(col), lo=0.01)
    for r in rows_of("com.samsung.health.height"):
        c.put("height", _dt(r.get("start_time")), r.get("height"), lo=30, hi=260)

    metric_rows = c.rows()
    service.upsert_metrics(session, metric_rows)

    # --- sonno ---
    stages = defaultdict(list)
    for r in rows_of("com.samsung.health.sleep_stage"):
        a, b, stage = _dt(r.get("start_time")), _dt(r.get("end_time")), SLEEP_STAGES.get(r.get("stage", ""))
        if a and b and stage and r.get("sleep_id"):
            stages[r["sleep_id"]].append(StageIn(start=a, end=b, stage=stage))
    naps = [(a, b) for r in rows_of("com.samsung.shealth.vitality.nap_data")
            if (a := _dt(r.get("start_time"))) and (b := _dt(r.get("end_time")))]
    sleep_counts = Counter()
    for r in rows_of("com.samsung.shealth.sleep"):
        start, end, uid = _dt(r.get("start_time")), _dt(r.get("end_time")), r.get("datauuid")
        if not (start and end and uid and end > start):
            continue
        is_nap = service.looks_like_nap(start, end) or any(a < end and b > start for a, b in naps)
        cycles = _num(r.get("sleep_cycle"))
        _, status = service.upsert_sleep(session, SleepIn(
            external_id=f"sh:{uid}", source=SOURCE, start_time=start, end_time=end, is_nap=is_nap,
            duration_min=_num(r.get("sleep_duration")), efficiency=_clamp(r.get("efficiency")),
            score=_clamp(r.get("sleep_score")), mental_recovery=_num(r.get("mental_recovery")),
            physical_recovery=_num(r.get("physical_recovery")), cycles=int(cycles) if cycles is not None else None,
            stages=stages.get(uid, [])))
        sleep_counts[status] += 1
        sleep_counts["stages"] += len(stages.get(uid, []))

    # --- righe grezze ---
    raw_counts = {}
    for dataset, name in sorted(csvs.items()):
        if dataset in SKIP_RAW:
            continue
        rows = []
        for i, r in enumerate(parse_csv(reader.read(name))):
            rows.append({"dataset": dataset, "external_id": r.get("datauuid") or f"row{i}",
                         "start_time": _dt(r.get("start_time") or r.get("day_time") or r.get("create_time")),
                         "data": json.dumps(r, ensure_ascii=False)})
        # stessa chiave due volte nello stesso file: vince l'ultima
        unique = list({row["external_id"]: row for row in rows}.values())
        if unique:
            raw_counts[dataset] = service.upsert_raw(session, unique)

    # --- censimento dei file JSON collegati (serie fini, dettagli) ---
    json_files: dict[str, dict] = defaultdict(lambda: {"files": 0})
    for n in reader.names:
        parts = re.split(r"[/\\]", n)
        if n.endswith(".json") and "jsons" in parts:
            json_files[parts[parts.index("jsons") + 1]]["files"] += 1

    session.commit()
    return {
        "sleep": dict(sleep_counts),
        "metrics": dict(sorted(Counter(r["metric"] for r in metric_rows).items())),
        "raw": raw_counts,
        "json_files": {k: v["files"] for k, v in sorted(json_files.items())},
    }


def _clamp(v) -> float | None:
    n = _num(v)
    return None if n is None else max(0.0, min(100.0, n))
