"""Confronta la ricerca alimenti di TiDB e del DB locale sulle stesse query: top-5 affiancati e tempi.

Uso (dall'ambiente del server, con TIDB_* nell'ambiente o nel file .env della radice):
  python scripts/food_db/compare.py --foods-db .../foods.db [--queries-file nomi.json] [query ...]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QUERIES = ["mela", "petto di pollo", "riso basmati", "yogurt greco", "olio extravergine d'oliva",
                   "pasta barilla", "uova", "latte parzialmente scremato", "pane integrale", "banana"]


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--foods-db", required=True)
    ap.add_argument("--queries-file", help="JSON: lista di nomi, o {'names': [...]}")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("queries", nargs="*")
    args = ap.parse_args()

    load_env()
    os.environ["FOOD_DB_PATH"] = args.foods_db
    sys.path.insert(0, str(ROOT / "server"))
    from app import config
    from app.food import search

    queries = list(args.queries)
    if args.queries_file:
        data = json.loads(Path(args.queries_file).read_text(encoding="utf-8"))
        queries += data["names"] if isinstance(data, dict) else data
    queries = queries or DEFAULT_QUERIES

    times = {"local": [], "tidb": []}
    for q in queries:
        print(f"\n### {q}")
        out = {}
        for backend in ("local", "tidb"):
            config.FOOD_DB = backend
            search.search_foods(q, top_k=1) if not times[backend] else None    # primo giro: carica modello e connessioni
            t = time.perf_counter()
            rows, errors = search.search_foods(q, top_k=args.top)
            times[backend].append(time.perf_counter() - t)
            out[backend] = [f"{r['name'][:38]} | {(r.get('brand') or '')[:14]} | {r['calories_100g']:.0f} kcal"
                            for r in rows] + [f"ERRORE {e}" for e in errors]
        for i in range(max(len(out["local"]), len(out["tidb"]))):
            left = out["local"][i] if i < len(out["local"]) else ""
            right = out["tidb"][i] if i < len(out["tidb"]) else ""
            print(f"  {left:<66} {right}")
    for backend, ts in times.items():
        ts = sorted(ts)
        print(f"\n{backend}: mediana {ts[len(ts) // 2] * 1000:.0f} ms, massimo {ts[-1] * 1000:.0f} ms")


if __name__ == "__main__":
    main()
