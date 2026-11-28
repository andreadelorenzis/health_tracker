"""Fill a server with ~90 days of realistic demo data, for trying the dashboard and taking screenshots.

Usage (on an empty database, e.g. a separate DATA_DIR):
    python scripts/seed_demo.py http://localhost:8091 <INGEST_TOKEN> [--days 90] [--seed 7]

Everything goes through the public API, like the Android app and the dashboard do: runs, gym workouts (which
also become activities), sleep with stages, daily metrics (steps, heart rate, HRV, energy...), body measurements,
nutrition goals, meals with supplements and saved meals. The demo profile is a recreational runner who lifts
twice a week and is slowly cutting (78 -> ~75.5 kg).
Running it twice duplicates meals and measurements: start from an empty database.
"""
import argparse
import json
import math
import random
import urllib.request
import uuid
from datetime import date, datetime, time, timedelta, timezone

LOCAL = timezone(timedelta(hours=1))          # Europe/Rome in winter; good enough for demo data
M_PER_DEG_LAT = 111_195.0


class Api:
    def __init__(self, base: str, token: str):
        self.base, self.token = base.rstrip("/"), token

    def call(self, method: str, path: str, body=None):
        req = urllib.request.Request(f"{self.base}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"null")


def at(day: date, hh: int, mm: int = 0, jitter_min: int = 0) -> datetime:
    t = datetime.combine(day, time(hh, mm), LOCAL)
    return t + timedelta(minutes=random.randint(-jitter_min, jitter_min)) if jitter_min else t


# ---------- runs ----------

def fake_run(i: int, start: datetime, km: float, pace: float, hr_avg: float) -> dict:
    rnd = random.Random(i)
    total = km * pace
    pts, hr, speed = [], [], []
    lat, lon, heading = 45.4642, 9.1900, rnd.uniform(0, 2 * math.pi)
    t = 0
    while t <= total:
        v = 1000 / pace * (1 + 0.04 * math.sin(t / 240 + i) + rnd.uniform(-0.03, 0.03))
        heading += rnd.uniform(-0.15, 0.15) + (0.02 if (t // 600) % 2 else -0.02)
        lat += v * 5 * math.cos(heading) / M_PER_DEG_LAT
        lon += v * 5 * math.sin(heading) / (M_PER_DEG_LAT * math.cos(math.radians(lat)))
        ts = (start + timedelta(seconds=t)).isoformat()
        warm = min(1, t / 600)
        pts.append({"t": ts, "lat": lat, "lon": lon, "alt": 120 + 9 * math.sin(t / 700 + i) + 5 * math.sin(t / 230 + 2 * i)})
        drift = 6 * t / max(total, 1)                 # deriva cardiaca nel corso dell'uscita
        hr.append({"t": ts, "bpm": int(100 + warm * (hr_avg - 103 + drift) + rnd.uniform(-2.5, 2.5))})
        speed.append({"t": ts, "mps": round(v, 3)})
        t += 5
    return {
        "external_id": f"demo-run-{i}", "source": "health_connect",
        "start_time": start.isoformat(), "end_time": (start + timedelta(seconds=total)).isoformat(),
        "distance_m": km * 1000, "steps": int(total / 60 * rnd.uniform(164, 176)),
        "calories": km * 68, "elevation_gain_m": rnd.uniform(10, 60),
        "route": pts, "hr": hr, "speed": speed,
    }


def seed_runs(api: Api, days: list[date]) -> set[date]:
    """Dalla più recente (ieri) all'indietro: c'è sempre una corsa nella settimana in corso."""
    runs, run_days, i, k = [], set(), 0, len(days) - 1
    while k >= 0:
        d = days[k]
        kind = "long" if d.weekday() == 6 else ("tempo" if i % 3 == 1 else "easy")
        km = {"long": random.choice([14, 16, 18, 21.1]), "tempo": random.choice([8, 10]),
              "easy": random.choice([5, 6, 7.5, 8])}[kind]
        progress = k / len(days)
        pace = {"long": 345, "tempo": 300, "easy": 340}[kind] - 15 * progress + random.uniform(-8, 8)
        hr = {"long": 134, "tempo": 158, "easy": 128}[kind] - 3 * progress
        runs.append(fake_run(i, at(d, 7, 0, 25), km, pace, hr))
        run_days.add(d)
        k -= random.choice([2, 2, 3])
        i += 1
    runs.reverse()
    for j in range(0, len(runs), 5):
        api.call("POST", "/api/ingest/runs", {"runs": runs[j:j + 5]})
    print(f"  runs: {len(runs)}")
    return run_days


# ---------- gym ----------

# esercizio, kg iniziali, ripetizioni, serie, kg in più ogni due settimane
FULL_BODY_A = [("Barbell_Squat", 60, 5, 4, 2.5), ("Barbell_Bench_Press_-_Medium_Grip", 52.5, 6, 4, 2.5),
               ("Bent_Over_Barbell_Row", 45, 8, 3, 2.5), ("Plank", None, None, 3, 0)]
FULL_BODY_B = [("Barbell_Deadlift", 80, 5, 3, 5), ("Standing_Military_Press", 32.5, 6, 4, 1.25),
               ("Wide-Grip_Lat_Pulldown", 45, 10, 3, 2.5), ("Split_Squat_with_Dumbbells", 14, 10, 3, 1),
               ("Dumbbell_Bicep_Curl", 10, 12, 2, 0.5)]


def template_body(name: str, plan) -> dict:
    blocks = [{"kind": "straight", "name": "Riscaldamento", "exercises": [
        {"exercise_id": "Side_Lateral_Raise", "sets": [{"type": "warmup", "reps": 15, "weight_kg": 4}] * 2}]}]
    main = []
    for ex, kg, reps, n, _step in plan:
        sets = [{"type": "normal", "duration_s": 45} if kg is None else
                {"type": "normal", "reps": reps, "reps_max": reps + 2, "weight_kg": kg, "rest_s": 120}] * n
        main.append({"exercise_id": ex, "rest_s": 90 if kg is None else 120, "sets": sets})
    blocks.append({"kind": "straight", "name": "Forza", "exercises": main})
    return {"name": name, "notes": "Demo: full body due volte a settimana, progressione lineare.", "blocks": blocks}


def session_doc(template_id: int, name: str, plan, start: datetime, week: int, rnd: random.Random) -> dict:
    t = start + timedelta(minutes=6)
    exercises = []
    for b_index, block in enumerate([[("Side_Lateral_Raise", 4, 15, 2, 0, "warmup")],
                                     [(*p, "normal") for p in plan]]):
        for ex, kg, reps, n, step, set_type in block:
            sets = []
            for s in range(n):
                rest = 0 if s == 0 else rnd.randint(80, 150)
                t += timedelta(seconds=rest + (45 if kg is None else rnd.randint(25, 50)))
                weight = None if kg is None else kg + step * week
                done_reps = None if reps is None else max(1, reps + rnd.choice([0, 0, 1, -1]) - (1 if s == n - 1 else 0))
                sets.append({
                    "id": uuid.uuid4().hex, "set_type": set_type, "status": "done",
                    "target_reps": reps, "target_weight_kg": weight, "target_duration_s": 45 if kg is None else None,
                    "reps": done_reps, "weight_kg": weight, "duration_s": rnd.randint(40, 60) if kg is None else None,
                    "rest_s": 90 if kg is None else 120, "rest_taken_s": rest or None,
                    "rpe": None if set_type == "warmup" else round(rnd.uniform(6.5, 9), 1),
                    "completed_at": t.isoformat(),
                })
            exercises.append({"exercise_id": ex, "block_index": b_index, "block_kind": "straight",
                              "block_name": "Riscaldamento" if b_index == 0 else "Forza", "sets": sets})
    return {"template_id": template_id, "name": name, "started_at": start.isoformat(),
            "ended_at": (t + timedelta(minutes=4)).isoformat(), "status": "completed",
            "rpe": round(rnd.uniform(6.5, 8.5), 1), "source": "web", "exercises": exercises}


def seed_gym(api: Api, days: list[date], run_days: set[date]):
    ta = api.call("POST", "/api/gym/templates", template_body("Full body A", FULL_BODY_A))
    tb = api.call("POST", "/api/gym/templates", template_body("Full body B", FULL_BODY_B))
    rnd = random.Random(11)
    n, flip = 0, False
    for k, d in enumerate(days):
        if d.weekday() not in (1, 4):                 # martedì e venerdì
            continue
        start = at(d, 18, 30, 30)
        if start + timedelta(hours=1, minutes=30) > datetime.now(LOCAL):
            continue                                  # niente allenamenti nel futuro
        name, plan, tid = ("Full body B", FULL_BODY_B, tb["id"]) if flip else ("Full body A", FULL_BODY_A, ta["id"])
        flip = not flip
        api.call("PUT", f"/api/gym/sessions/{uuid.uuid4()}", session_doc(tid, name, plan, start, k // 14, rnd))
        n += 1
    print(f"  gym sessions: {n} (2 templates)")


# ---------- sleep and metrics ----------

def sleep_night(i: int, wake_day: date) -> dict:
    rnd = random.Random(1000 + i)
    weekend = wake_day.weekday() >= 5
    start = at(wake_day - timedelta(days=1), 23, 15, 35) + (timedelta(minutes=40) if weekend else timedelta())
    stages, t = [], start + timedelta(minutes=rnd.randint(6, 18))
    stages.append({"start": start.isoformat(), "end": t.isoformat(), "stage": "awake"})
    cycles = rnd.choice([4, 5, 5, 5, 6])
    for c in range(cycles):
        deep = max(5, rnd.gauss(28 - c * 6, 5))
        for stage, minutes in (("light", rnd.gauss(35, 7)), ("deep", deep), ("light", rnd.gauss(12, 4)),
                               ("rem", rnd.gauss(12 + c * 5, 4)), ("awake", rnd.choice([0, 0, 2, 4]))):
            if minutes < 1:
                continue
            end = t + timedelta(minutes=minutes)
            stages.append({"start": t.isoformat(), "end": end.isoformat(), "stage": stage})
            t = end
    asleep = sum((datetime.fromisoformat(s["end"]) - datetime.fromisoformat(s["start"])).total_seconds()
                 for s in stages if s["stage"] != "awake") / 60
    total = (t - start).total_seconds() / 60
    return {"external_id": f"demo-sleep-{i}", "source": "samsung_health",
            "start_time": start.isoformat(), "end_time": t.isoformat(),
            "duration_min": round(asleep), "efficiency": round(100 * asleep / total, 1),
            "score": round(min(98, max(55, 60 + (asleep - 360) / 6 + rnd.uniform(-6, 6)))),
            "mental_recovery": round(rnd.uniform(60, 95)), "physical_recovery": round(rnd.uniform(60, 95)),
            "cycles": cycles, "stages": stages}


def seed_sleep_and_metrics(api: Api, days: list[date], run_days: set[date]):
    nights = [sleep_night(i, d) for i, d in enumerate(days)]
    for j in range(0, len(nights), 50):
        api.call("POST", "/api/ingest/sleep", {"sessions": nights[j:j + 50]})
    rnd = random.Random(5)
    points = []
    for k, d in enumerate(days):
        midnight = f"{d.isoformat()}T00:00:00"     # metriche giornaliere: mezzanotte locale scritta come UTC
        fitness = k / len(days)
        steps = rnd.randint(6500, 11000) + (9000 if d in run_days else 0)
        points += [
            {"metric": "steps", "t": midnight, "value": steps},
            {"metric": "distance_day", "t": midnight, "value": round(steps * 0.74)},
            {"metric": "floors", "t": midnight, "value": rnd.randint(3, 18)},
            {"metric": "active_calories", "t": midnight, "value": round(steps * 0.045 + rnd.uniform(-40, 40))},
            {"metric": "rest_calories", "t": midnight, "value": rnd.randint(1680, 1760)},
            {"metric": "active_time_min", "t": midnight, "value": rnd.randint(45, 120)},
            {"metric": "sleeping_hr", "t": midnight, "value": round(57 - 3 * fitness + rnd.uniform(-2, 2))},
            {"metric": "sleeping_hrv", "t": midnight, "value": round(52 + 10 * fitness + rnd.uniform(-8, 8))},
            {"metric": "energy_score", "t": midnight, "value": rnd.randint(62, 94)},
        ]
        if k >= len(days) - 14:                    # ultime due settimane: battito durante il giorno
            for h in range(0, 24, 1):
                bpm = 54 + (14 if 8 <= h <= 22 else 0) + rnd.uniform(-4, 6)
                points.append({"metric": "heart_rate", "t": at(d, h).astimezone(timezone.utc).replace(tzinfo=None).isoformat(),
                               "value": round(bpm)})
        if k % 7 == 0:
            points.append({"metric": "respiratory_rate", "t": f"{d.isoformat()}T04:00:00", "value": round(rnd.uniform(13, 15.5), 1)})
            points.append({"metric": "blood_oxygen", "t": f"{d.isoformat()}T04:00:00", "value": round(rnd.uniform(95, 98.5), 1)})
    api.call("POST", "/api/ingest/metrics", {"source": "samsung_health", "points": points})
    print(f"  sleep: {len(nights)} nights, metrics: {len(points)} points")


# ---------- body, goals ----------

def seed_body(api: Api, days: list[date]):
    rnd = random.Random(3)
    n = 0
    for k, d in enumerate(days):
        progress = k / len(days)
        when = at(d, 7, 40).isoformat()
        if k % 3 == 0 or k == len(days) - 1:
            kg = round(78.2 - 2.6 * progress + rnd.uniform(-0.35, 0.35), 1)
            api.call("POST", "/api/gym/measurements", {"kind": "weight", "value": kg, "ts": when})
            fat = round(18.5 - 2 * progress + rnd.uniform(-0.3, 0.3), 1)
            utc = at(d, 7, 40).astimezone(timezone.utc).replace(tzinfo=None).isoformat()
            api.call("POST", "/api/ingest/metrics", {"source": "samsung_health", "points": [
                {"metric": "weight", "t": utc, "value": kg}, {"metric": "body_fat", "t": utc, "value": fat},
                {"metric": "skeletal_muscle_mass", "t": utc, "value": round(35.2 + 0.3 * progress + rnd.uniform(-0.2, 0.2), 1)},
                {"metric": "bmi", "t": utc, "value": round(kg / 1.79 ** 2, 1)}]})
            n += 1
        if k % 7 == 0:
            api.call("POST", "/api/gym/measurements", {"kind": "waist", "value": round(86 - 3 * progress + rnd.uniform(-0.4, 0.4), 1), "ts": when})
            api.call("POST", "/api/gym/measurements", {"kind": "body_fat", "value": round(18.5 - 2 * progress + rnd.uniform(-0.3, 0.3), 1), "ts": when})
            api.call("POST", "/api/gym/measurements", {"kind": "arm_r", "value": round(34.5 + 0.4 * progress + rnd.uniform(-0.2, 0.2), 1), "ts": when})
            n += 3
    api.call("PUT", "/api/food/goals", {"goal": "cut", "target_rate_pct": -0.4, "calories": 2250,
                                        "protein_g_per_kg": 2.0, "fiber_g": 30})
    print(f"  body measurements: {n}, goals: cut 2250 kcal")


# ---------- meals ----------

# name, brand, group, kcal, protein, carbs, fat, fiber (per 100 g), grams, unit/amount
FOODS = {
    "yogurt":      ("Yogurt greco 0%", "", "latticini", 57, 10, 3.6, 0.2, 0, 250, ("g", 250)),
    "avena":       ("Fiocchi d'avena", "", "cereali_integrali", 372, 13.5, 58.7, 7, 10, 60, ("g", 60)),
    "whey":        ("Proteine whey", "Demo", "latticini", 390, 78, 6, 6, 0, 30, ("g", 30)),
    "banana":      ("Banana", "", "frutta", 89, 1.1, 22.8, 0.3, 2.6, 120, ("pz", 1)),
    "fette":       ("Fette biscottate integrali", "", "cereali_integrali", 380, 12, 68, 6, 9, 32, ("pz", 4)),
    "marmellata":  ("Marmellata di albicocche", "", "dolci", 250, 0.4, 60, 0, 1, 20, ("g", 20)),
    "latte":       ("Latte parzialmente scremato", "", "latticini", 46, 3.3, 4.9, 1.6, 0, 200, ("ml", 200)),
    "pasta":       ("Pasta integrale", "", "cereali_integrali", 350, 13, 64, 2.5, 8, 100, ("g", 100)),
    "riso":        ("Riso basmati", "", "cereali_raffinati", 350, 7.5, 78, 0.6, 1.3, 90, ("g", 90)),
    "pollo":       ("Petto di pollo", "", "carne_bianca", 110, 23, 0, 1.5, 0, 180, ("g", 180)),
    "tonno":       ("Tonno al naturale", "", "pesce", 103, 25, 0, 0.6, 0, 120, ("g", 120)),
    "ceci":        ("Ceci lessati", "", "legumi", 120, 7, 17, 2.5, 6, 150, ("g", 150)),
    "lenticchie":  ("Lenticchie lessate", "", "legumi", 116, 9, 20, 0.4, 8, 150, ("g", 150)),
    "insalata":    ("Insalata mista", "", "verdura", 20, 1.4, 2.5, 0.3, 1.8, 100, ("g", 100)),
    "zucchine":    ("Zucchine", "", "verdura", 17, 1.2, 3.1, 0.3, 1, 200, ("g", 200)),
    "pomodori":    ("Pomodori", "", "verdura", 18, 0.9, 3.9, 0.2, 1.2, 150, ("g", 150)),
    "olio":        ("Olio extravergine d'oliva", "", "grassi_aggiunti", 884, 0, 0, 100, 0, 15, ("g", 15)),
    "pane":        ("Pane integrale", "", "cereali_integrali", 240, 9, 45, 2.5, 7, 80, ("g", 80)),
    "mozzarella":  ("Mozzarella light", "", "latticini", 165, 20, 1, 9, 0, 125, ("g", 125)),
    "salmone":     ("Salmone", "", "pesce", 208, 20, 0, 13, 0, 170, ("g", 170)),
    "uova":        ("Uova", "", "uova", 143, 12.6, 0.7, 9.5, 0, 165, ("pz", 3)),
    "patate":      ("Patate al forno", "", "altro", 93, 2.5, 21, 0.1, 2.2, 250, ("g", 250)),
    "manzo":       ("Bistecca di manzo", "", "carne_rossa", 150, 22, 0, 7, 0, 180, ("g", 180)),
    "crudo":       ("Prosciutto crudo", "", "carne_lavorata", 270, 26, 0, 18, 0, 50, ("g", 50)),
    "pizza":       ("Pizza margherita", "", "piatto_misto", 250, 11, 33, 8, 2, 320, ("pz", 1)),
    "birra":       ("Birra chiara", "", "alcol", 43, 0.5, 3.6, 0, 0, 330, ("ml", 330)),
    "gelato":      ("Gelato al cioccolato", "", "dolci", 210, 3.5, 25, 11, 0, 100, ("g", 100)),
    "mela":        ("Mela", "", "frutta", 52, 0.3, 14, 0.2, 2.4, 180, ("pz", 1)),
    "mandorle":    ("Mandorle", "", "frutta_secca", 579, 21, 22, 50, 12.5, 30, ("g", 30)),
    "barretta":    ("Barretta proteica", "Demo", "dolci", 380, 30, 35, 12, 5, 60, ("pz", 1)),
    "verdure":     ("Verdure grigliate", "", "verdura", 45, 2, 6, 1.5, 3, 200, ("g", 200)),
}

BREAKFASTS = [["yogurt", "avena", "banana"], ["latte", "fette", "marmellata", "whey"], ["yogurt", "avena", "mela"]]
LUNCHES = [["pasta", "pomodori", "olio", "insalata"], ["riso", "pollo", "zucchine", "olio"],
           ["pasta", "ceci", "olio", "insalata"], ["pane", "tonno", "pomodori", "olio"], ["riso", "lenticchie", "verdure", "olio"]]
DINNERS = [["salmone", "patate", "insalata", "olio"], ["uova", "pane", "zucchine", "olio"],
           ["pollo", "verdure", "pane", "olio"], ["manzo", "insalata", "patate", "olio"], ["mozzarella", "pomodori", "pane", "olio"]]
SNACKS = [["mela", "mandorle"], ["barretta"], ["yogurt", "whey"], ["banana", "whey"]]


def item(key: str, rnd: random.Random) -> dict:
    name, brand, group, kcal, p, c, f, fib, grams, (unit, amount) = FOODS[key]
    k = rnd.choice([0.9, 1, 1, 1.1]) if unit in ("g", "ml") and key != "olio" else 1
    g = round(grams * k)
    return {"kind": "food", "source": "db", "ref_id": f"demo-{key}", "name": name, "brand": brand,
            "amount": round(amount * k) if unit in ("g", "ml") else amount, "unit": unit, "amount_g": g,
            "estimated_amount": unit == "pz", "food_group": group,
            "base_calories_100g": kcal, "base_protein_100g": p, "base_carbs_100g": c, "base_fat_100g": f,
            "base_fiber_100g": fib}


def seed_meals(api: Api, days: list[date]):
    catalog = {i["name"]: i for i in api.call("GET", "/api/food/catalog")["items"]}
    rnd = random.Random(9)
    meals = 0
    for d in days:
        weekend = d.weekday() >= 5
        plan = [("colazione", 7, 45, rnd.choice(BREAKFASTS)), ("pranzo", 13, 10, rnd.choice(LUNCHES)),
                ("cena", 20, 30, ["pizza", "birra"] if d.weekday() == 5 else rnd.choice(DINNERS))]
        if rnd.random() < 0.85:
            plan.append(("spuntino pomeriggio", 16, 30, rnd.choice(SNACKS)))
        if weekend and rnd.random() < 0.5:
            plan.append(("spuntino pomeriggio", 17, 0, ["gelato"]))
        if d.weekday() == 6 and rnd.random() < 0.6:
            plan[1] = ("pranzo", 13, 30, ["pasta", "crudo", "insalata", "olio"])
        for meal_type, hh, mm, foods in plan:
            if at(d, hh, mm) > datetime.now(LOCAL):
                continue                              # niente pasti nel futuro
            items = [item(k, rnd) for k in foods]
            text = ", ".join(f"{i['amount']:g} {i['unit']} {i['name'].lower()}" for i in items)
            api.call("POST", "/api/meals", {"eaten_at": at(d, hh, mm, 15).replace(tzinfo=None).isoformat(),
                                            "meal_type": meal_type, "raw_text": text, "items": items})
            meals += 1
        # integratori del catalogo: creatina quasi sempre, omega 3 spesso, vitamina D d'inverno a giorni alterni
        for name, chance, amount in (("Creatina monoidrato", 0.92, 5), ("Omega 3", 0.75, 2), ("Vitamina D3", 0.5, 2000)):
            if name in catalog and rnd.random() < chance:
                api.call("POST", f"/api/food/catalog/{catalog[name]['id']}/apply",
                         {"day": d.isoformat(), "meal_type": "colazione", "amount": amount})
    api.call("POST", "/api/food/saved", {"name": "Colazione proteica", "meal_type": "colazione",
                                         "items": [item(k, random.Random(1)) for k in ["yogurt", "avena", "banana"]]})
    api.call("POST", "/api/food/saved", {"name": "Riso, pollo e zucchine", "meal_type": "pranzo",
                                         "items": [item(k, random.Random(1)) for k in ["riso", "pollo", "zucchine", "olio"]]})
    print(f"  meals: {meals}, saved meals: 2, supplements from the catalog")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base")
    ap.add_argument("token")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    random.seed(args.seed)
    api = Api(args.base, args.token)
    today = datetime.now(LOCAL).date()
    days = [today - timedelta(days=args.days - 1 - k) for k in range(args.days)]
    print(f"Demo data from {days[0]} to {days[-1]} on {args.base}")
    run_days = seed_runs(api, days[:-1])
    seed_gym(api, days, run_days)
    seed_sleep_and_metrics(api, days, run_days)
    seed_body(api, days)
    seed_meals(api, days)
    print("Done.")


if __name__ == "__main__":
    main()
