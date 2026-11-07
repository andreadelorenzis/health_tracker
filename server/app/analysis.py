"""Calcoli sugli stream di una corsa: timeline distanza/tempo, splits, best effort."""
import math
from datetime import datetime

BEST_EFFORT_DISTANCES = [1000, 5000, 10000, 21097]
MAX_GAP_S = 30  # buco tra campioni di velocità oltre il quale consideriamo una pausa


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def build_timeline(start: datetime, route=None, speed=None, official_distance=None):
    """Ritorna [(secondi dall'inizio, distanza cumulata m)].

    Usa il GPS se c'è, altrimenti integra la velocità. Se conosciamo la distanza
    ufficiale e la timeline non si discosta troppo, la riscaliamo per farla combaciare.
    """
    pts: list[tuple[float, float]] = []
    if route and len(route) >= 2:
        route = sorted(route, key=lambda p: p.ts)
        cum = 0.0
        prev = route[0]
        pts.append(((prev.ts - start).total_seconds(), 0.0))
        for p in route[1:]:
            cum += haversine_m(prev.lat, prev.lon, p.lat, p.lon)
            pts.append(((p.ts - start).total_seconds(), cum))
            prev = p
    elif speed and len(speed) >= 2:
        speed = sorted(speed, key=lambda s: s.ts)
        cum = 0.0
        prev = speed[0]
        pts.append(((prev.ts - start).total_seconds(), 0.0))
        for s in speed[1:]:
            dt = (s.ts - prev.ts).total_seconds()
            if 0 < dt <= MAX_GAP_S:
                cum += (prev.mps + s.mps) / 2 * dt
            pts.append(((s.ts - start).total_seconds(), cum))
            prev = s
    else:
        return []

    total = pts[-1][1]
    if official_distance and total > 0 and 0.8 <= official_distance / total <= 1.25:
        k = official_distance / total
        pts = [(t, d * k) for t, d in pts]
    return pts


def _time_at(pts, target_d):
    """Interpola il tempo in cui si raggiunge la distanza target (pts ordinati)."""
    lo, hi = 0, len(pts) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if pts[mid][1] < target_d:
            lo = mid + 1
        else:
            hi = mid
    if lo == 0:
        return pts[0][0]
    (t0, d0), (t1, d1) = pts[lo - 1], pts[lo]
    if d1 == d0:
        return t1
    return t0 + (t1 - t0) * (target_d - d0) / (d1 - d0)


def splits(pts, split_m=1000):
    """Lista di {km, distance_m, time_s, pace_s_per_km} per ogni km (+ ultimo parziale)."""
    if len(pts) < 2:
        return []
    total = pts[-1][1]
    out, prev_t, k = [], pts[0][0], 1
    while k * split_m <= total:
        t = _time_at(pts, k * split_m)
        out.append({"km": k, "distance_m": split_m, "time_s": t - prev_t,
                    "pace_s_per_km": (t - prev_t) * 1000 / split_m})
        prev_t, k = t, k + 1
    rest = total - (k - 1) * split_m
    if rest >= 50:
        t = pts[-1][0] - prev_t
        out.append({"km": k, "distance_m": rest, "time_s": t, "pace_s_per_km": t * 1000 / rest})
    return out


def best_efforts(pts, distances=BEST_EFFORT_DISTANCES):
    """{distanza: miglior tempo in secondi} con finestra scorrevole a due puntatori."""
    res = {}
    if len(pts) < 2:
        return res
    for d in distances:
        if pts[-1][1] < d:
            continue
        best, i = math.inf, 0
        for j in range(len(pts)):
            while i + 1 < j and pts[j][1] - pts[i + 1][1] >= d:
                i += 1
            if pts[j][1] - pts[i][1] >= d:
                best = min(best, pts[j][0] - pts[i][0])
        if best < math.inf:
            res[d] = best
    return res


def pace_series(pts, window_s=30, max_points=600):
    """Velocità (m/s) lisciata su una finestra, derivata dalla timeline."""
    if len(pts) < 2:
        return []
    out, i = [], 0
    for j in range(len(pts)):
        while pts[j][0] - pts[i][0] > window_s:
            i += 1
        dt = pts[j][0] - pts[i][0]
        if dt > 0:
            out.append((pts[j][0], (pts[j][1] - pts[i][1]) / dt))
    return downsample(out, max_points)


def downsample(seq, max_points=600):
    if len(seq) <= max_points:
        return list(seq)
    step = len(seq) / max_points
    return [seq[int(i * step)] for i in range(max_points)]
