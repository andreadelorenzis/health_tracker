"""Crea il pacchetto delle immagini degli esercizi, scaricato dal server al primo avvio (EXERCISE_IMAGES_URL).

Le immagini sono quelle di free-exercise-db (github.com/yuhonas/free-exercise-db, Unlicense) allo stesso commit
fissato nel server (server/app/gym/exercises.py, IMAGES_COMMIT). Il pacchetto contiene solo le immagini elencate in
server/app/gym/data/exercises.json, con i percorsi usati dal server (es. Air_Bike/0.jpg), più manifest.json.

Uscita in --out-dir: exercise-images.zip ed exercise-images.zip.sha256 (formato sha256sum).
Solo libreria standard:  python scripts/exercise_images/build_pack.py --out-dir .../release
"""
import argparse
import hashlib
import io
import json
import os
import re
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXERCISES_PY = ROOT / "server" / "app" / "gym" / "exercises.py"
EXERCISES_JSON = ROOT / "server" / "app" / "gym" / "data" / "exercises.json"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()

    commit = re.search(r'IMAGES_COMMIT = "([0-9a-f]{40})"', EXERCISES_PY.read_text(encoding="utf-8")).group(1)
    wanted = sorted({img for e in json.loads(EXERCISES_JSON.read_text(encoding="utf-8")) for img in e.get("images") or []})
    print(f"free-exercise-db @ {commit[:12]}: {len(wanted)} immagini elencate in exercises.json")

    url = f"https://codeload.github.com/yuhonas/free-exercise-db/zip/{commit}"
    print(f"Scarico {url} ...")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "health-tracker"}), timeout=120) as r:
        archive = zipfile.ZipFile(io.BytesIO(r.read()))
    prefix = f"free-exercise-db-{commit}/exercises/"
    available = {n[len(prefix):]: n for n in archive.namelist() if n.startswith(prefix) and not n.endswith("/")}
    missing = [w for w in wanted if w not in available]
    if missing:
        print(f"Attenzione: {len(missing)} immagini non presenti nel repository, es. {missing[:3]}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / "exercise-images.zip"
    tmp = out.with_suffix(".zip.tmp")
    files = [w for w in wanted if w in available]
    size = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:       # jpg già compressi
        for rel in files:
            data = archive.read(available[rel])
            size += len(data)
            z.writestr(rel, data)
        z.writestr("manifest.json", json.dumps({"source": "https://github.com/yuhonas/free-exercise-db",
                                                "license": "Unlicense", "commit": commit, "files": len(files)}))
    os.replace(tmp, out)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (args.out_dir / "exercise-images.zip.sha256").write_text(f"{digest}  exercise-images.zip\n", encoding="utf-8")
    print(f"Creato {out}: {len(files)} immagini, {size / 1e6:.0f} MB, sha256 {digest}")


if __name__ == "__main__":
    main()
