"""Intervals and recoveries of an interval workout, like the «Intervals» table of Samsung Health.

Two sources, the second wins over the first:
- automatic: from per-second speed, fast stretches (intervals) are separated from slow ones (recoveries);
- exact: the Samsung Health export says which interval each sample belongs to and its type
  (saved in RunExtra.data["intervals"] by the importer, with start/end in UTC).

Duration, distance, pace, HR and cadence of each interval are computed from the saved streams.
"""
from bisect import bisect_left, bisect_right
from datetime import datetime

WORK, RECOVERY, WARMUP, EXTRA = "work", "recovery", "warmup", "extra"

SMOOTH_S = 5            # centered moving average ±5 s on speed
MIN_SEGMENT_S = 20      # shorter stretches merge with their neighbors (a sprint, a traffic light)
MIN_WORK_S = 30         # an interval lasts at least 30 s
MIN_REPS = 3            # fewer than 3 intervals: it is a run with some pauses, not an interval workout
MIN_RATIO = 1.5         # intervals are at least 1.5 times faster than recoveries
MIN_WORK_SPEED = 2.0    # m/s: slower than 8:20/km they are not running intervals
MAX_WORK_CV = 0.35      # intervals of similar duration (variation ≤35%)...
MAX_RECOVERY_CV = 0.15  # ...or equal recoveries (pyramids): otherwise it is a long run with random pauses
MIN_RECOVERY_SHARE = 0.1  # recoveries are worth at least 10% of the interval time
# the watch speed (Galaxy Watch) follows pace changes with a delay: calibrated on the exact intervals
# of the Samsung export, acceleration shows ~11 s after the interval starts, slowing down ~15 s after it ends
START_LAG_S = 11
END_LAG_S = 15


def _smooth(speed: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out, i, j, acc = [], 0, 0, 0.0
    for t, _ in speed:
        while j < len(speed) and speed[j][0] <= t + SMOOTH_S:
            acc += speed[j][1]
            j += 1
        while speed[i][0] < t - SMOOTH_S:
            acc -= speed[i][1]
            i += 1
        out.append((t, acc / (j - i)))
    return out


def _cv(xs: list[float]) -> float:
    m = sum(xs) / len(xs)
    return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5 / m if m else 0.0


def _otsu(values: list[float]) -> float | None:
    """Threshold that best separates two speed groups (Otsu's method on 100 levels)."""
    lo, hi = min(values), max(values)
    if hi - lo < 0.5:
        return None
    bins = 100
    hist = [0] * bins
    for v in values:
        hist[min(bins - 1, int((v - lo) / (hi - lo) * bins))] += 1
    total, sum_all = len(values), sum(k * h for k, h in enumerate(hist))
    best, best_k, w0, sum0 = -1.0, None, 0, 0.0
    for k in range(bins - 1):
        w0 += hist[k]
        sum0 += k * hist[k]
        w1 = total - w0
        if not w0 or not w1:
            continue
        m0, m1 = sum0 / w0, (sum_all - sum0) / w1
        var = w0 * w1 * (m0 - m1) ** 2
        if var > best:
            best, best_k = var, k
    return None if best_k is None else lo + (best_k + 1) * (hi - lo) / bins


def detect(speed: list[tuple[float, float]]) -> list[tuple[float, float, str]]:
    """[(start s, end s, type)] from the speed samples [(seconds from start, m/s)]; [] if they are not intervals."""
    if len(speed) < 120:
        return []
    sm = _smooth(sorted(speed))
    thr = _otsu([v for _, v in sm])
    if thr is None:
        return []
    fast = [v for _, v in sm if v >= thr]
    slow = [v for _, v in sm if v < thr]
    if not fast or not slow:
        return []
    fast_mean, slow_mean = sum(fast) / len(fast), sum(slow) / len(slow)
    if fast_mean < MIN_WORK_SPEED or fast_mean < MIN_RATIO * max(slow_mean, 0.3):
        return []

    # consecutive fast/slow stretches: [start, end, fast?]
    segs: list[list] = []
    for k, (t, v) in enumerate(sm):
        is_fast = v >= thr
        if segs and segs[-1][2] == is_fast:
            continue
        if segs:
            segs[-1][1] = t
        segs.append([t, t, is_fast])
    segs[-1][1] = sm[-1][0]

    # the shortest stretch under the threshold joins its neighbor, until there are none left
    while len(segs) > 1:
        k = min(range(len(segs)), key=lambda x: segs[x][1] - segs[x][0])
        if segs[k][1] - segs[k][0] >= MIN_SEGMENT_S:
            break
        segs[k][2] = not segs[k][2]
        merged = [segs[0]]
        for s in segs[1:]:
            if s[2] == merged[-1][2]:
                merged[-1][1] = s[1]
            else:
                merged.append(s)
        segs = merged

    work = [s for s in segs if s[2] and s[1] - s[0] >= MIN_WORK_S]
    if len(work) < MIN_REPS:
        return []
    first, last = segs.index(work[0]), segs.index(work[-1])
    rec = [s[1] - s[0] for s in segs[first:last] if not s[2]]
    work_s = [s[1] - s[0] for s in work]
    if _cv(work_s) > MAX_WORK_CV and (len(rec) < 2 or _cv(rec) > MAX_RECOVERY_CV):
        return []
    if sum(rec) < MIN_RECOVERY_SHARE * sum(work_s):
        return []                                # a few short stops in a continuous run

    # boundaries moved earlier by the speed delay, without leaving the activity or inverting a stretch
    for k in range(1, len(segs)):
        b = segs[k][0] - (START_LAG_S if segs[k][2] else END_LAG_S)
        b = max(b, segs[k - 1][0] + 1, sm[0][0])
        segs[k - 1][1] = segs[k][0] = b
    out = []
    for k, (a, b, is_fast) in enumerate(segs):
        kind = WORK if is_fast else WARMUP if k < first else RECOVERY
        if is_fast and b - a < MIN_WORK_S:
            kind = EXTRA
        out.append((a, b, kind))
    return out


def _dist_at(pts: list[tuple[float, float]], times: list[float], t: float) -> float:
    k = bisect_left(times, t)
    if k <= 0:
        return pts[0][1]
    if k >= len(pts):
        return pts[-1][1]
    (t0, d0), (t1, d1) = pts[k - 1], pts[k]
    return d0 if t1 == t0 else d0 + (d1 - d0) * (t - t0) / (t1 - t0)


def _mean_in(samples: list[tuple[float, float]], times: list[float], a: float, b: float) -> float | None:
    vals = [v for _, v in samples[bisect_left(times, a):bisect_right(times, b)] if v > 0]
    return sum(vals) / len(vals) if vals else None


def summarize(segments: list[tuple[float, float, str]], pts, hr, cadence,
              distances: list[float | None] | None = None) -> list[dict]:
    """One row per interval. `distances` (from the exact source) wins over the distance computed from the timeline."""
    pt_t, hr_t, cad_t = [p[0] for p in pts], [h[0] for h in hr], [c[0] for c in cadence]
    rows, rep = [], 0
    for k, (a, b, kind) in enumerate(segments):
        dist = distances[k] if distances and distances[k] is not None else \
            (_dist_at(pts, pt_t, b) - _dist_at(pts, pt_t, a) if pts else None)
        if kind == WORK:
            rep += 1
        dur = b - a
        rows.append({"kind": kind, "rep": rep if kind == WORK else None, "start_s": round(a, 1),
                     "duration_s": round(dur, 1), "distance_m": round(dist, 1) if dist is not None else None,
                     "pace_s_per_km": round(dur * 1000 / dist, 1) if dist and dist > 1 else None,
                     "avg_hr": _mean_in(hr, hr_t, a, b), "avg_cadence": _mean_in(cadence, cad_t, a, b)})
    return rows


def exact_segments(stored: list[dict], start: datetime) -> tuple[list[tuple[float, float, str]], list[float | None]]:
    """Intervals saved from the export (UTC ISO times) → seconds from the start of the activity."""
    segs, dists = [], []
    for it in stored:
        a = (datetime.fromisoformat(it["start"]) - start).total_seconds()
        b = (datetime.fromisoformat(it["end"]) - start).total_seconds()
        segs.append((a, b, it.get("kind") or EXTRA))
        dists.append(it.get("distance_m"))
    return segs, dists


def run_intervals(start: datetime, is_run: bool, stored: list[dict] | None, pts, speed, hr, cadence) -> dict | None:
    """{"source": "samsung"|"auto", "items": [...]} or None if it is not an interval workout."""
    if stored:
        segs, dists = exact_segments(stored, start)
        return {"source": "samsung", "items": summarize(segs, pts, hr, cadence, dists)}
    if not is_run:
        return None
    segs = detect(speed)
    return {"source": "auto", "items": summarize(segs, pts, hr, cadence)} if segs else None
