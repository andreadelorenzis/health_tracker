"""Nutrition analysis: trend of calories and macros, comparison with goals and previous period, most frequent meals and
foods, calories per meal type, supplement consistency.

Averages are over logged days only (with at least one meal): a day without logs is not a fasting
day. Weeks from Monday, calendar months; the «previous period» comparison uses rolling windows (last 7/30
days against the previous 7/30), so a period that just started does not look empty.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from sqlmodel import Session, select

from .. import config
from ..models import SavedMeal
from ..timeutil import local
from .day import MEAL_TYPES as TYPES
from .service import MACROS, load_meals, supplement_key

PERIODS = ("week", "month")
_MONTHS = ("gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic")


def today() -> date:
    return datetime.now(config.LOCAL_TZ).date()


def _days(session: Session, start: date, end: date) -> dict[date, dict]:
    """Totals per local day (only days with meals), with kcal per meal type."""
    meals, by_meal = load_meals(session, start, end)
    out: dict[date, dict] = {}
    for meal in meals:
        d = out.setdefault(local(meal.eaten_at).date(), {**{m: 0.0 for m in MACROS}, "meals": 0,
                                                         "by_type": defaultdict(float)})
        d["meals"] += 1
        kcal = 0.0
        for i in by_meal[meal.id]:
            for m in MACROS:
                d[m] += getattr(i, m) or 0
            kcal += i.calories or 0
        d["by_type"][meal.meal_type if meal.meal_type in TYPES else "altro"] += kcal
    return out


def _period_start(d: date, period: str) -> date:
    return d - timedelta(days=d.weekday()) if period == "week" else d.replace(day=1)


def _next(start: date, period: str) -> date:
    if period == "week":
        return start + timedelta(days=7)
    return (start.replace(day=28) + timedelta(days=4)).replace(day=1)


def _periods(period: str, n: int) -> list[tuple[date, date]]:
    """The last n periods [start, end) up to the current one."""
    cur = _period_start(today(), period)
    starts = [cur]
    for _ in range(n - 1):
        prev = _period_start(starts[-1] - timedelta(days=1), period)
        starts.append(prev)
    return [(s, _next(s, period)) for s in reversed(starts)]


def _label(start: date, period: str) -> str:
    return f"{start.day} {_MONTHS[start.month - 1]}" if period == "week" else f"{_MONTHS[start.month - 1]} {start:%y}"


def _avg(days: list[dict], key: str) -> float | None:
    return round(sum(d[key] for d in days) / len(days), 1) if days else None


def trends(session: Session, period: str = "week", n: int = 12) -> dict:
    """Daily average of kcal and macros per week or month, over logged days."""
    spans = _periods(period, n)
    days = _days(session, spans[0][0], today())
    out = []
    for start, end in spans:
        logged = [d for k, d in days.items() if start <= k < end]
        out.append({"start": start.isoformat(), "label": _label(start, period), "logged_days": len(logged),
                    "days": min((end - start).days, (today() - start).days + 1),
                    **{m: _avg(logged, m) for m in MACROS},
                    "by_type": {t: (round(sum(d["by_type"].get(t, 0) for d in logged) / len(logged)) if logged else None)
                                for t in (*TYPES, "altro")}})
    from ..insights import get_goals
    return {"period": period, "periods": out, "targets": get_goals(session)["targets"]}


def summary(session: Session, period: str = "week") -> dict:
    """Last 7 (or 30) days against the goal and against the previous 7 (or 30) days."""
    span = 7 if period == "week" else 30
    end = today()
    cur_start, prev_start = end - timedelta(days=span - 1), end - timedelta(days=2 * span - 1)
    days = _days(session, prev_start, end)
    cur = [d for k, d in days.items() if k >= cur_start]
    prev = [d for k, d in days.items() if k < cur_start]
    from ..insights import get_goals
    targets = get_goals(session)["targets"]
    rows = []
    for m in MACROS:
        a, b = _avg(cur, m), _avg(prev, m)
        rows.append({"key": m, "avg": a, "previous": b, "target": targets.get(m),
                     "delta_pct": round((a - b) / b * 100) if a is not None and b else None,
                     "target_pct": round(a / targets[m] * 100) if a is not None and targets.get(m) else None})
    return {"period": period, "span_days": span, "logged_days": len(cur), "previous_logged_days": len(prev),
            "from": cur_start.isoformat(), "to": end.isoformat(), "rows": rows}


def top(session: Session, days: int = 90, by: str = "food", limit: int = 15) -> dict:
    """Most frequent foods (by name) or meals (saved meal, or same set of items)."""
    start = today() - timedelta(days=days - 1)
    meals, by_meal = load_meals(session, start, today())
    if by == "food":
        count, grams, names, kcal = Counter(), defaultdict(float), {}, defaultdict(float)
        for meal in meals:
            for i in by_meal[meal.id]:
                if i.kind != "food":
                    continue
                k = i.name.strip().casefold()
                count[k] += 1
                grams[k] += i.amount_g or 0
                kcal[k] += i.calories or 0
                names.setdefault(k, i.name.strip())
        rows = [{"name": names[k], "count": c, "grams": round(grams[k]), "kcal": round(kcal[k])}
                for k, c in count.most_common(limit)]
        return {"by": by, "days": days, "rows": rows}
    saved_names = {s.id: s.name for s in session.exec(select(SavedMeal)).all()}
    count, labels, kcal = Counter(), {}, defaultdict(float)
    for meal in meals:
        items = [i for i in by_meal[meal.id] if i.kind == "food"]
        if not items:
            continue
        if meal.saved_meal_id and meal.saved_meal_id in saved_names:
            k, label = f"saved:{meal.saved_meal_id}", saved_names[meal.saved_meal_id]
        else:
            k = "|".join(sorted({i.name.strip().casefold() for i in items}))
            main = sorted(items, key=lambda i: -(i.calories or 0))
            label = " + ".join(dict.fromkeys(i.name.strip() for i in main))
        count[k] += 1
        labels.setdefault(k, label)
        kcal[k] += sum(i.calories or 0 for i in items)
    rows = [{"name": labels[k], "count": c, "kcal": round(kcal[k] / c), "saved": k.startswith("saved:")}
            for k, c in count.most_common(limit) if c > 1]
    return {"by": by, "days": days, "rows": rows}


def supplements(session: Session, days: int = 56) -> dict:
    """Days each supplement was taken and consistency: days taken / days since the start of the window."""
    end = today()
    start = end - timedelta(days=days - 1)
    meals, by_meal = load_meals(session, start, end)
    taken: dict[tuple, set] = defaultdict(set)
    names, amounts = {}, defaultdict(float)
    for meal in meals:
        day = local(meal.eaten_at).date()
        for i in by_meal[meal.id]:
            if i.kind != "supplement":
                continue
            key, name = supplement_key(i)
            taken[key].add(day)
            names.setdefault(key, name)
            amounts[key] += i.amount or 0
    from .service import catalog_id
    from ..models import CatalogItem
    ids = {cid for (k, _u) in taken if (cid := catalog_id(k))}
    cat = {c.id: c.name for c in session.exec(select(CatalogItem).where(CatalogItem.id.in_(ids)))} if ids else {}
    # same supplement written with different units (capsula, pillola...): a single row, with the most used unit
    groups: dict[str, list[tuple]] = defaultdict(list)
    for key in taken:
        name = cat.get(catalog_id(key[0]), names[key])
        groups[" ".join(name.lower().split())].append((key, name))
    rows = []
    for keys in groups.values():
        ds = set().union(*(taken[k] for k, _ in keys))
        main, name = max(keys, key=lambda kn: len(taken[kn[0]]))
        first = min(ds)
        span = (end - first).days + 1
        rows.append({"name": name, "unit": main[1],
                     "catalog_id": next((c for k, _ in keys if (c := catalog_id(k[0]))), None),
                     "days": sorted(d.isoformat() for d in ds), "taken": len(ds), "since": first.isoformat(),
                     "adherence_pct": round(len(ds) / span * 100), "avg_amount": round(amounts[main] / len(taken[main]), 2)})
    rows.sort(key=lambda r: (-r["taken"], r["name"]))
    return {"from": start.isoformat(), "to": end.isoformat(), "days": days, "rows": rows}
