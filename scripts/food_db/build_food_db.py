"""Crea foods.db (DB alimenti locale) da Open Food Facts + USDA FoodData Central, e il pacchetto da pubblicare.

Sorgenti:
  - OFF: food.parquet da https://huggingface.co/datasets/openfoodfacts/product-database (licenza ODbL)
  - FDC: Foundation Foods e SR Legacy in JSON da https://fdc.nal.usda.gov/download-datasets (pubblico dominio)

Uscita in --out-dir:
  foods.db              il DB, pronto da mettere in data/
  foods.db.gz           il pacchetto per la release (lo scarica il server al primo avvio)
  foods.db.gz.sha256    checksum nel formato di sha256sum

Uso (dipendenze in scripts/food_db/requirements.txt):
  python scripts/food_db/build_food_db.py --off .../food.parquet --fdc-foundation .../FDC_foundation_foods.json \
      --fdc-sr .../FDC_SR_legacy.json --out-dir .../release [--gpu] [--limit 20000]

Gli id sono quelli delle sorgenti (barcode OFF, fdcId), quindi le voci dei pasti già salvate restano valide.
Rispetto al vecchio notebook (food_tracker/data_upload_tidb.ipynb) recupera gli alimenti FDC Foundation con
l'energia solo in 2047/2048, i prodotti OFF senza tag di qualità (NULL) e quelli con l'energia solo in kJ.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import shutil
import sqlite3

import time
from pathlib import Path

import duckdb
import numpy as np


def _load_localdb():
    """server/app/food/localdb.py caricato come file, senza importare il resto del server."""
    import importlib.util
    path = Path(__file__).resolve().parents[2] / "server" / "app" / "food" / "localdb.py"
    spec = importlib.util.spec_from_file_location("localdb", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_ldb = _load_localdb()
DIM, EMBEDDING_MODEL, SCHEMA = _ldb.DIM, _ldb.EMBEDDING_MODEL, _ldb.SCHEMA
connect, normalize, to_bits, to_int8 = _ldb.connect, _ldb.normalize, _ldb.to_bits, _ldb.to_int8
write_bits, read_bits, hamming_top = _ldb.write_bits, _ldb.read_bits, _ldb.hamming_top

KJ_PER_KCAL = 4.184
FDC_SCANS = 9_999_999          # gli alimenti generici FDC salgono in classifica a parità di punteggio (come prima)

OFF_SQL = """
WITH extracted AS (
    SELECT
        code AS id,
        COALESCE(
            list_extract(list_filter(product_name, x -> x.lang = 'it'), 1).text,
            list_extract(list_filter(product_name, x -> x.lang = 'en'), 1).text,
            list_extract(product_name, 1).text
        ) AS name,
        TRIM(brands) AS brand,
        serving_size,
        list_extract(list_filter(nutriments, n -> n.name = 'energy-kcal'), 1)."100g" AS kcal,
        COALESCE(list_extract(list_filter(nutriments, n -> n.name = 'energy-kj'), 1)."100g",
                 list_extract(list_filter(nutriments, n -> n.name = 'energy'), 1)."100g") AS kj,
        list_extract(list_filter(nutriments, n -> n.name = 'proteins'), 1)."100g" AS protein_100g,
        list_extract(list_filter(nutriments, n -> n.name = 'carbohydrates'), 1)."100g" AS carbs_100g,
        list_extract(list_filter(nutriments, n -> n.name = 'fat'), 1)."100g" AS fat_100g,
        COALESCE(list_extract(list_filter(nutriments, n -> n.name = 'fiber'), 1)."100g", 0.0) AS fiber_100g,
        COALESCE(unique_scans_n, scans_n, 0) AS scans,
        COALESCE(completeness, 0.0) AS completeness,
        data_quality_errors_tags
    FROM read_parquet(?)
    WHERE COALESCE(obsolete, false) = false AND COALESCE(no_nutrition_data, false) = false
), cal AS (
    SELECT *, COALESCE(kcal, kj / 4.184) AS calories_100g, kcal IS NULL AND kj IS NOT NULL AS from_kj
    FROM extracted
)
SELECT
    id, TRIM(name) AS name, NULLIF(brand, '') AS brand, serving_size,
    ROUND(calories_100g::DOUBLE, 1) AS calories_100g,
    ROUND(protein_100g::DOUBLE, 1) AS protein_100g,
    ROUND(carbs_100g::DOUBLE, 1) AS carbs_100g,
    ROUND(fat_100g::DOUBLE, 1) AS fat_100g,
    ROUND(fiber_100g::DOUBLE, 1) AS fiber_100g,
    scans::INTEGER AS scans, completeness::DOUBLE AS completeness, from_kj
FROM cal
WHERE
    id IS NOT NULL AND TRIM(id) != ''
    AND name IS NOT NULL AND TRIM(name) != ''
    AND calories_100g BETWEEN 0 AND 950
    AND protein_100g BETWEEN 0 AND 100
    AND carbs_100g BETWEEN 0 AND 100
    AND fat_100g BETWEEN 0 AND 100
    AND (protein_100g + carbs_100g + fat_100g) <= 105
    AND COALESCE(len(data_quality_errors_tags), 0) = 0
"""

# nutrienti FDC: kcal (1008), Atwater generale e specifico (2047, 2048), kJ (1062)
FDC_ENERGY_KCAL = (1008, 2047, 2048)
FDC_ENERGY_KJ = 1062
FDC_MACROS = {"protein": 1003, "fat": 1004, "carbs": 1005, "fiber": 1079}


def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def fdc_rows(path: Path, key: str) -> list[dict]:
    foods = json.loads(path.read_text(encoding="utf-8"))[key]
    out = []
    for food in foods:
        if not food or food.get("fdcId") is None or not food.get("description"):
            continue
        amounts = {}
        for n in food.get("foodNutrients") or []:
            nid = (n.get("nutrient") or {}).get("id")
            value = n.get("amount", n.get("median"))
            if nid is not None and value is not None and nid not in amounts:
                amounts[nid] = float(value)
        kcal = next((amounts[i] for i in FDC_ENERGY_KCAL if i in amounts), None)
        if kcal is None and FDC_ENERGY_KJ in amounts:
            kcal = amounts[FDC_ENERGY_KJ] / KJ_PER_KCAL
        macros = {k: amounts.get(i) for k, i in FDC_MACROS.items()}
        if kcal is None or None in (macros["protein"], macros["fat"], macros["carbs"]):
            continue
        out.append({"id": str(food["fdcId"]), "name": food["description"].strip(), "brand": None,
                    "serving_size": None, "calories_100g": round(kcal, 1),
                    "protein_100g": round(macros["protein"], 1), "carbs_100g": round(macros["carbs"], 1),
                    "fat_100g": round(macros["fat"], 1), "fiber_100g": round(macros["fiber"] or 0.0, 1),
                    "scans": FDC_SCANS, "completeness": 1.0, "from_kj": False})
    return out


def clean(value, max_len: int | None = None):
    if value is None:
        return None
    s = str(value).replace("\x00", "").strip()
    return (s[:max_len] if max_len else s) or None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--off", type=Path, required=True)
    ap.add_argument("--fdc-foundation", type=Path, required=True)
    ap.add_argument("--fdc-sr", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--gpu", action="store_true", help="embedding su GPU (fastembed-gpu + CUDA)")
    ap.add_argument("--limit", type=int, default=0, help="solo i primi N prodotti OFF (prove veloci)")
    ap.add_argument("--batch", type=int, default=8192)
    ap.add_argument("--no-package", action="store_true", help="non crea foods.db.gz e il checksum")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / "foods.db"
    tmp = args.out_dir / "foods.db.building"
    tmp.unlink(missing_ok=True)
    started = time.time()

    # ---- sorgenti ----
    con = duckdb.connect()
    log(f"Filtro OFF da {args.off} ...")
    sql = OFF_SQL + (f" LIMIT {int(args.limit)}" if args.limit else "")
    con.execute(f"CREATE TEMP TABLE off AS {sql}", [str(args.off)])
    n_off_raw = con.execute("SELECT count(*) FROM off").fetchone()[0]
    n_from_kj = con.execute("SELECT count(*) FROM off WHERE from_kj").fetchone()[0]
    log(f"OFF: {n_off_raw:,} prodotti validi ({n_from_kj:,} con le kcal ricavate dai kJ)")

    fdc = fdc_rows(args.fdc_foundation, "FoundationFoods")
    n_foundation = len(fdc)
    fdc += fdc_rows(args.fdc_sr, "SRLegacyFoods")
    log(f"FDC: {len(fdc):,} alimenti generici ({n_foundation} Foundation, {len(fdc) - n_foundation} SR Legacy)")
    import pyarrow as pa
    con.register("fdc_rows", pa.Table.from_pylist(fdc))
    con.execute("CREATE TEMP TABLE fdc AS SELECT * FROM fdc_rows")

    # stesso criterio di prima: a parità di id vince OFF (prima occorrenza), poi FDC
    dup_off = con.execute("SELECT count(*) - count(DISTINCT id) FROM off").fetchone()[0]
    clash = con.execute("SELECT count(*) FROM fdc WHERE id IN (SELECT id FROM off)").fetchone()[0]
    con.execute("""
        CREATE TEMP TABLE merged AS
        SELECT * EXCLUDE (src, ord, rn) FROM (
            SELECT *, row_number() OVER (PARTITION BY id ORDER BY src, ord) AS rn FROM (
                SELECT *, 0 AS src, row_number() OVER () AS ord FROM off
                UNION ALL BY NAME
                SELECT *, 1 AS src, row_number() OVER () AS ord FROM fdc
            )
        ) WHERE rn = 1
    """)
    total = con.execute("SELECT count(*) FROM merged").fetchone()[0]
    log(f"Uniti: {total:,} alimenti (id doppi in OFF: {dup_off}, id FDC già presenti in OFF: {clash})")

    # ---- embedding e scrittura ----
    from fastembed import TextEmbedding
    providers = None
    if args.gpu:
        import onnxruntime as ort
        ort.preload_dlls()
        providers = ["CUDAExecutionProvider"]
    encoder = TextEmbedding(EMBEDDING_MODEL, providers=providers)

    db = connect(tmp)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=MEMORY;")
    db.executescript(SCHEMA)
    reader = con.execute("SELECT * FROM merged").fetch_record_batch(args.batch)
    rowid = 0
    all_bits = np.zeros((total, _ldb.BITS_BYTES), dtype=np.uint8)
    t0 = time.time()
    db.execute("BEGIN")
    for batch in reader:
        rows = batch.to_pylist()
        texts = [f"{r['brand'] or ''} {r['name'] or ''}".strip() for r in rows]
        vecs = normalize(np.array(list(encoder.embed(texts, batch_size=512)), dtype=np.float32))
        q8, bits = to_int8(vecs), to_bits(vecs)
        food_rows = []
        all_bits[rowid:rowid + len(rows)] = bits
        for r, v8 in zip(rows, q8):
            rowid += 1
            food_rows.append((rowid, clean(r["id"], 64), clean(r["name"], 512), clean(r["brand"], 255),
                              clean(r["serving_size"], 255), r["calories_100g"], r["protein_100g"],
                              r["carbs_100g"], r["fat_100g"], r["fiber_100g"] or 0.0, r["scans"] or 0,
                              r["completeness"] or 0.0, v8.tobytes()))
        db.executemany("INSERT INTO foods VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", food_rows)
        rate = rowid / max(time.time() - t0, 1e-6)
        print(f"\r  {rowid:,}/{total:,} ({rate:,.0f}/s, restano {(total - rowid) / max(rate, 1):,.0f} s)   ",
              end="", flush=True)
    if rowid != total:
        raise SystemExit(f"Scritte {rowid} righe invece di {total}")
    write_bits(db, all_bits)
    db.execute("COMMIT")
    print()

    log("Indice full-text ...")
    db.execute("INSERT INTO foods_fts(foods_fts) VALUES ('rebuild')")
    off_mtime = dt.datetime.fromtimestamp(args.off.stat().st_mtime).date().isoformat()
    meta = {"version": dt.date.today().strftime("%Y%m%d"), "embedding_model": EMBEDDING_MODEL, "dim": DIM,
            "foods": total, "off_products": total - (len(fdc) - clash), "fdc_foods": len(fdc) - clash,
            "off_source_date": off_mtime, "limit": args.limit or None,
            "licenses": "Open Food Facts: ODbL (https://opendatacommons.org/licenses/odbl/); "
                        "USDA FoodData Central: pubblico dominio (CC0)"}
    db.executemany("INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
    db.commit()
    log("VACUUM ...")
    db.execute("VACUUM")
    # verifica: il file si riapre in sola lettura e una ricerca vettoriale risponde
    check = db.execute("SELECT count(*) FROM foods").fetchone()[0]
    db.close()
    ro = connect(tmp, readonly=True)
    probe = to_bits(normalize(np.array(list(encoder.embed(["banana"])))))[0]
    index = read_bits(ro)
    hits = hamming_top(index, probe, 3) if len(index) == total else []
    ro.close()
    if check != total or len(hits) != 3:
        raise SystemExit(f"Verifica fallita: {check} righe, {len(hits)} risultati")
    os.replace(tmp, out)
    log(f"Creato {out} ({out.stat().st_size / 1e9:.2f} GB, {total:,} alimenti)")

    if not args.no_package:
        gz = args.out_dir / "foods.db.gz"
        log("Comprimo ...")
        with out.open("rb") as src, gzip.open(gz.with_suffix(".gz.tmp"), "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst, 1 << 22)
        os.replace(gz.with_suffix(".gz.tmp"), gz)
        digest = sha256_file(gz)
        (args.out_dir / "foods.db.gz.sha256").write_text(f"{digest}  foods.db.gz\n", encoding="utf-8")
        log(f"Pacchetto: {gz} ({gz.stat().st_size / 1e9:.2f} GB), sha256 {digest}")
    log(f"Fatto in {(time.time() - started) / 60:.1f} minuti")


if __name__ == "__main__":
    main()
