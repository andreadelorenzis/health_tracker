"""Nutrition score, per week (Monday-Sunday): half diet quality, half goal.

It uses only grams per food group and kcal/macros of the logged items, so it does not change depending on how
a meal is written. At least 4 logged days in the week are needed.

**Healthy eating (0-100)**: 10 components from 0 to 10, linear between the minimum and the maximum. As in HEI-2020
(Healthy Eating Index; Krebs-Smith 2018, Shams-White 2023) amounts are per 1000 kcal, so the score does not
reward eating more; some components come from AHEI-2010 (Chiuve 2012) and DQI-I (Kim 2003):
  1. vegetables ≥150 g/1000 kcal (HEI; WHO: ≥400 g a day of fruit and vegetables)
  2. fruit ≥100 g/1000 kcal (HEI)
  3. legumes + nuts ≥40 g/1000 kcal (AHEI)
  4. whole grains ≥50% of grains (HEI: whole versus refined)
  5. fiber ≥14 g/1000 kcal, 0 below 5 (Dietary Guidelines / IOM)
  6. fish ≥300 g per week, about 2 servings (AHA)
  7. red + processed meat (processed counts double) ≤50 g a day, 0 from 150 (AHEI, WCRF)
  8. sweets and sugary drinks ≤6.5% of kcal, 0 from 26% (HEI, added sugars; WHO <10%)
  9. alcohol 0 g a day, 0 points from 20 g (WHO 2023: no amount is safe)
 10. macro distribution: protein 10-35%, fat 20-35%, carbs 45-65% of kcal (AMDR, DQI-I);
     each macro loses points up to 10 percentage points outside the range.

**Goal (0-100)**, by type (healthy diet, cut, maintain, bulk):
  - energy (40): average kcal against the goal chosen by the user (not the default 2000 kcal); full within ±5%,
    zero at ±25%;
  - protein (30): g per kg within the type's range: cut 1.8-2.7 (Helms 2014, ISSN 2017), bulk 1.6-2.2
    (Morton 2018), maintain 1.2-2.0 (ISSN), healthy diet 0.8-1.6 (EFSA, PRI 0.83); zero at half the minimum, no penalty above the maximum (beyond
    it is not needed, but does no harm). Without weight: against the goal in grams;
  - weight trend (20): slope of the line of the weights of the last 14 days, in % of weight per week,
    against the goal or typical values: cut −1.0…−0.5 (Garthe 2011, Helms 2014), bulk +0.25…+0.5
    (Iraki 2019), maintain and healthy diet ±0.25; zero at 0.5 points outside;
  - consistency (10): share of logged days with kcal within ±15% of the goal.
A component without data (e.g. no weight or no kcal goal) does not count: its points are
redistributed over the others.

**Grade** = 0.5 × healthy + 0.5 × goal (only healthy if the goal cannot be computed).
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlmodel import Session, select

from ..healthdata.models import Metric
from ..timeutil import local, to_utc_naive
from .service import load_meals
from .stats import _label, _periods, today

MIN_DAYS = 4
PROTEIN_RANGES = {"healthy": (0.8, 1.6), "cut": (1.8, 2.7), "maintain": (1.2, 2.0), "bulk": (1.6, 2.2)}
RATE_RANGES = {"healthy": (-0.25, 0.25), "cut": (-1.0, -0.5), "maintain": (-0.25, 0.25), "bulk": (0.25, 0.5)}
MACRO_RANGES = {"protein": (10, 35), "fat": (20, 35), "carbs": (45, 65)}
GROUP_KEYS = ("verdura", "frutta", "legumi", "frutta_secca", "cereali_integrali", "cereali_raffinati", "pesce",
              "carne_rossa", "carne_lavorata")


def _lin(value: float, zero: float, full: float, max_points: float = 10) -> float:
    """Linear points: 0 at `zero`, full at `full` (works in both directions)."""
    if full == zero:
        return max_points
    t = (value - zero) / (full - zero)
    return round(max(0.0, min(1.0, t)) * max_points, 1)


def _band(value: float, lo: float, hi: float, zero_margin: float, max_points: float) -> float:
    """Full inside [lo, hi], drops to 0 at `zero_margin` outside the range."""
    if lo <= value <= hi:
        return max_points
    off = lo - value if value < lo else value - hi
    return round(max(0.0, 1 - off / zero_margin) * max_points, 1)


def _week_data(session: Session, start: date, end: date) -> dict:
    """Totals of the week [start, end): logged days, kcal and macros per day, grams per group, alcohol."""
    meals, by_meal = load_meals(session, start, end - timedelta(days=1))
    days: dict[date, dict] = {}
    groups = defaultdict(float)
    sweets_kcal = alcohol_g = 0.0
    for meal in meals:
        d = days.setdefault(local(meal.eaten_at).date(), defaultdict(float))
        for i in by_meal[meal.id]:
            for m in ("calories", "protein", "carbs", "fat", "fiber"):
                d[m] += getattr(i, m) or 0
            g = i.food_group
            if g in GROUP_KEYS:
                groups[g] += i.amount_g or 0
            if g in ("dolci", "bevande_zuccherate"):
                sweets_kcal += i.calories or 0
            if g == "alcol":   # kcal not explained by carbs, protein and fat: 7 kcal per gram of alcohol
                alcohol_g += max(0.0, (i.calories or 0) - 4 * (i.carbs or 0) - 4 * (i.protein or 0) - 9 * (i.fat or 0)) / 7
    return {"days": days, "groups": groups, "sweets_kcal": sweets_kcal, "alcohol_g": alcohol_g}


def _health(w: dict) -> dict:
    days, g = w["days"], w["groups"]
    n = len(days)
    kcal = sum(d["calories"] for d in days.values())
    per1000 = (1000 / kcal) if kcal else 0
    macro_kcal = {"protein": sum(d["protein"] for d in days.values()) * 4,
                  "carbs": sum(d["carbs"] for d in days.values()) * 4,
                  "fat": sum(d["fat"] for d in days.values()) * 9}
    macro_tot = sum(macro_kcal.values()) or 1
    shares = {m: v / macro_tot * 100 for m, v in macro_kcal.items()}
    cereals = g["cereali_integrali"] + g["cereali_raffinati"]
    red = (g["carne_rossa"] + 2 * g["carne_lavorata"]) / n
    fish_week = g["pesce"] / n * 7
    sweets_pct = w["sweets_kcal"] / kcal * 100 if kcal else 0
    fiber = sum(d["fiber"] for d in days.values()) * per1000

    def comp(key, label, score, value, unit, target):
        return {"key": key, "label": label, "score": score, "max": 10, "value": round(value, 1), "unit": unit, "target": target}

    macro_pts = [_band(shares[m], lo, hi, 10, 10) for m, (lo, hi) in MACRO_RANGES.items()]
    comps = [
        comp("verdura", "Verdura", _lin(g["verdura"] * per1000, 0, 150), g["verdura"] * per1000, "g/1000 kcal", "≥ 150"),
        comp("frutta", "Frutta", _lin(g["frutta"] * per1000, 0, 100), g["frutta"] * per1000, "g/1000 kcal", "≥ 100"),
        comp("legumi_frutta_secca", "Legumi e frutta secca", _lin((g["legumi"] + g["frutta_secca"]) * per1000, 0, 40),
             (g["legumi"] + g["frutta_secca"]) * per1000, "g/1000 kcal", "≥ 40"),
        comp("integrali", "Cereali integrali", _lin(g["cereali_integrali"] / cereals * 100, 0, 50) if cereals else 10,
             g["cereali_integrali"] / cereals * 100 if cereals else 0, "% dei cereali", "≥ 50%"),
        comp("fibre", "Fibre", _lin(fiber, 5, 14), fiber, "g/1000 kcal", "≥ 14"),
        comp("pesce", "Pesce", _lin(fish_week, 0, 300), fish_week, "g a settimana", "≥ 300"),
        comp("carne_rossa", "Carne rossa e lavorata", _lin(red, 150, 50), red, "g al giorno (lavorata ×2)", "≤ 50"),
        comp("zuccheri", "Dolci e bevande zuccherate", _lin(sweets_pct, 26, 6.5), sweets_pct, "% delle kcal", "≤ 6,5%"),
        comp("alcol", "Alcol", _lin(w["alcohol_g"] / n, 20, 0), w["alcohol_g"] / n, "g al giorno", "0"),
        comp("macro", "Distribuzione dei macro", round(sum(macro_pts) / 3, 1), shares["protein"], "% kcal da proteine",
             f"P {shares['protein']:.0f}% · G {shares['fat']:.0f}% · C {shares['carbs']:.0f}%"),
    ]
    return {"score": round(sum(c["score"] for c in comps)), "components": comps}


def weights(session: Session, start: date, end: date) -> list[tuple[date, float]]:
    """Weights (kg) between start and end inclusive, from gym measurements and watch metrics; one per day (average)."""
    from ..gym.models import BodyMeasurement
    lo = to_utc_naive(datetime.combine(start, datetime.min.time()))
    hi = to_utc_naive(datetime.combine(end + timedelta(days=1), datetime.min.time()))
    by_day = defaultdict(list)
    for m in session.exec(select(BodyMeasurement).where(BodyMeasurement.kind == "weight", BodyMeasurement.ts >= lo,
                                                        BodyMeasurement.ts < hi)).all():
        by_day[local(m.ts).date()].append(m.value)
    for m in session.exec(select(Metric).where(Metric.metric == "weight", Metric.ts >= lo, Metric.ts < hi)).all():
        by_day[local(m.ts).date()].append(m.value)
    return sorted((d, sum(v) / len(v)) for d, v in by_day.items())


def weight_rate(points: list[tuple[date, float]]) -> float | None:
    """Slope of the least-squares line, in % of the average weight per week. 3 weights over at least 7 days are needed."""
    if len(points) < 3 or (points[-1][0] - points[0][0]).days < 7:
        return None
    xs = [(d - points[0][0]).days for d, _ in points]
    ys = [v for _, v in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if not den:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den       # kg per day
    return round(slope * 7 / my * 100, 2)


def _goal(session: Session, w: dict, goals: dict, week_end: date) -> dict:
    g, targets = goals["goals"], goals["targets"]
    kind = g.get("goal") or "healthy"
    days = w["days"]
    n = len(days)
    avg = {m: sum(d[m] for d in days.values()) / n for m in ("calories", "protein")}
    comps = []

    # calories count only if the user chose them: the default 2000 kcal are not their requirement
    kcal_t = targets.get("calories") if not goals.get("defaults", {}).get("calories") else None
    if kcal_t:
        diff = (avg["calories"] - kcal_t) / kcal_t * 100
        comps.append({"key": "energia", "label": "Calorie", "max": 40, "score": _band(diff, -5, 5, 20, 40),
                      "value": round(avg["calories"]), "unit": "kcal al giorno", "target": f"{kcal_t:.0f} ±5%"})
        within = sum(1 for d in days.values() if abs(d["calories"] - kcal_t) <= 0.15 * kcal_t)
        comps.append({"key": "costanza", "label": "Costanza", "max": 10, "score": round(within / n * 10, 1),
                      "value": within, "unit": f"giorni su {n} entro ±15%", "target": f"{n}"})

    pts = weights(session, week_end - timedelta(days=13), week_end)
    weight = pts[-1][1] if pts else goals.get("weight_kg")
    lo, hi = PROTEIN_RANGES[kind]
    if weight:
        gkg = avg["protein"] / weight
        comps.append({"key": "proteine", "label": "Proteine", "max": 30, "score": _band(gkg, lo, 99, lo / 2, 30),
                      "value": round(gkg, 2), "unit": "g per kg", "target": f"{lo:g}–{hi:g}".replace(".", ",")})
    elif targets.get("protein") and not goals.get("defaults", {}).get("protein"):
        ratio = avg["protein"] / targets["protein"]
        comps.append({"key": "proteine", "label": "Proteine", "max": 30, "score": _lin(ratio, 0.5, 0.9, 30),
                      "value": round(avg["protein"]), "unit": "g al giorno", "target": f"≥ {targets['protein']:.0f}"})

    rate = weight_rate(pts)
    if rate is not None:
        t = g.get("target_rate_pct")
        rlo, rhi = (t - 0.25, t + 0.25) if t is not None else RATE_RANGES[kind]
        comps.append({"key": "peso", "label": "Andamento del peso", "max": 20, "score": _band(rate, rlo, rhi, 0.5, 20),
                      "value": rate, "unit": "% del peso a settimana",
                      "target": f"{rlo:+.2f}…{rhi:+.2f}".replace(".", ",")})
    if not comps:
        return {"score": None, "components": [], "note": "Imposta l'obiettivo di calorie o di proteine per il punteggio dell'obiettivo"}
    got, possible = sum(c["score"] for c in comps), sum(c["max"] for c in comps)
    return {"score": round(got / possible * 100), "components": comps, "goal": kind,
            "note": None if possible == 100 else "Alcune componenti mancano di dati: i loro punti sono ridistribuiti sulle altre"}


def weekly(session: Session, weeks: int = 12) -> dict:
    from ..insights import get_goals
    goals = get_goals(session)
    out = []
    for start, end in _periods("week", weeks):
        w = _week_data(session, start, end)
        n = len(w["days"])
        row = {"week_start": start.isoformat(), "label": _label(start, "week"), "logged_days": n,
               "current": end > today(), "health": None, "goal": None, "total": None}
        if n >= MIN_DAYS:
            row["health"] = _health(w)
            row["goal"] = _goal(session, w, goals, min(end - timedelta(days=1), today()))
            g = row["goal"]["score"]
            row["total"] = round(0.5 * row["health"]["score"] + 0.5 * g) if g is not None else row["health"]["score"]
        out.append(row)
    return {"min_days": MIN_DAYS, "goal": goals["goals"].get("goal") or "healthy", "weeks": out}
