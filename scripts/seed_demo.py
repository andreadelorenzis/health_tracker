"""Manda al server ~3 mesi di corse finte, per provare la dashboard.

Uso: python scripts/seed_demo.py http://localhost:8090 <TOKEN>
I dati demo hanno external_id "demo-*": per toglierli, cancella data/health.db.
"""
import json
import math
import random
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

M_PER_DEG_LAT = 111_195.0


def fake_run(i, start, km, pace):
    random.seed(i)
    total = km * pace
    pts, hr, speed = [], [], []
    lat, lon, heading = 45.4642, 9.1900, random.uniform(0, 2 * math.pi)
    t = 0
    while t <= total:
        v = 1000 / pace * (1 + 0.08 * math.sin(t / 90) + random.uniform(-0.04, 0.04))
        heading += random.uniform(-0.15, 0.15) + (0.02 if (t // 600) % 2 else -0.02)
        lat += v * 5 * math.cos(heading) / M_PER_DEG_LAT
        lon += v * 5 * math.sin(heading) / (M_PER_DEG_LAT * math.cos(math.radians(lat)))
        ts = (start + timedelta(seconds=t)).isoformat()
        warm = min(1, t / 600)
        pts.append({"t": ts, "lat": lat, "lon": lon, "alt": 120 + 15 * math.sin(t / 400)})
        hr.append({"t": ts, "bpm": int(110 + warm * (48 + 300 / pace * 8) + random.uniform(-3, 3))})
        speed.append({"t": ts, "mps": round(v, 3)})
        t += 5
    return {
        "external_id": f"demo-{i}", "source": "health_connect",
        "start_time": start.isoformat(), "end_time": (start + timedelta(seconds=total)).isoformat(),
        "distance_m": km * 1000, "steps": int(total / 60 * random.uniform(164, 176)),
        "calories": km * 68, "elevation_gain_m": random.uniform(10, 60),
        "route": pts, "hr": hr, "speed": speed,
    }


def main(base, token):
    now = datetime.now(timezone.utc).replace(hour=6, minute=30, second=0, microsecond=0)
    runs, day, i = [], 90, 0
    while day > 0:
        km = random.choice([5, 6, 7.5, 8, 10, 12, 15]) if i % 4 else random.choice([14, 16, 18, 21.1])
        pace = 330 - (90 - day) * 0.25 + random.uniform(-15, 15) + (15 if km > 13 else 0)
        runs.append(fake_run(i, now - timedelta(days=day), km, pace))
        day -= random.choice([2, 2, 3, 3, 4])
        i += 1
    for k in range(0, len(runs), 5):
        req = urllib.request.Request(
            f"{base}/api/ingest/runs", data=json.dumps({"runs": runs[k:k + 5]}).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        print(urllib.request.urlopen(req).read().decode())


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"), sys.argv[2])
