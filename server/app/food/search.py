"""Ricerca alimenti sugli shard TiDB (vettoriale + full-text su nome e marca).

Portata da food_tracker/llm_food_logger.py. L'embedding usa fastembed (ONNX) con lo stesso
modello all-MiniLM-L6-v2 con cui sono stati calcolati i vettori nel DB, senza torch.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import pymysql

from .. import config

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
COLUMNS = "id, name, brand, serving_size_g, calories_100g, protein_100g, carbs_100g, fat_100g, fiber_100g, scans, completeness"
NUMERIC = ("calories_100g", "protein_100g", "carbs_100g", "fat_100g", "fiber_100g", "score", "completeness")

_encoder = None
_encoder_lock = threading.Lock()


def get_encoder():
    global _encoder
    with _encoder_lock:
        if _encoder is None:
            from fastembed import TextEmbedding
            print("Loading embedding model...")
            _encoder = TextEmbedding(MODEL_NAME)
    return _encoder


def shard_configs() -> list[dict]:
    return [{"host": config.TIDB_HOST, "user": config.TIDB_USER, "password": config.TIDB_PASSWORD,
             "database": f"db{i}"} for i in range(1, config.TIDB_SHARDS + 1)]


def query_single_shard(db_config: dict, vector_str: str, query_text: str, top_k: int) -> tuple[list[dict], str | None]:
    vector_sql = f"""
        SELECT /*+ READ_FROM_STORAGE(TIKV[foods]) */ {COLUMNS},
               VEC_COSINE_DISTANCE(embedding, %s) AS score
        FROM foods
        ORDER BY score ASC, scans DESC, completeness DESC LIMIT %s;
    """
    name_sql = f"""
        SELECT {COLUMNS}, 0.001 AS score
        FROM foods
        WHERE MATCH(name) AGAINST(%s IN NATURAL LANGUAGE MODE)
        ORDER BY scans DESC, completeness DESC
        LIMIT %s;
    """
    brand_sql = f"""
        SELECT {COLUMNS}, 0.001 AS score
        FROM foods
        WHERE MATCH(brand) AGAINST(%s IN NATURAL LANGUAGE MODE)
        ORDER BY scans DESC, completeness DESC
        LIMIT %s;
    """

    shard_results = []
    try:
        conn = pymysql.connect(**db_config, port=config.TIDB_PORT, ssl={"ssl_verify_cert": True})
        with conn.cursor(pymysql.cursors.DictCursor) as cursor:
            cursor.execute(vector_sql, (vector_str, top_k))
            shard_results.extend(cursor.fetchall())

            for sql in (name_sql, brand_sql):
                try:
                    cursor.execute(sql, (query_text, top_k))
                    shard_results.extend(cursor.fetchall())
                except Exception:
                    pass

        conn.close()
    except Exception as e:
        return shard_results, f"{db_config['database']}: {e}"

    return shard_results, None


def search_foods(query_text: str, top_k: int = 5) -> tuple[list[dict], list[str]]:
    """Restituisce (migliori risultati, errori degli shard)."""
    query_vector = next(iter(get_encoder().embed([query_text])))
    vector_str = f"[{','.join(map(str, query_vector.tolist()))}]"

    shards = shard_configs()
    merged, errors = {}, []
    with ThreadPoolExecutor(max_workers=len(shards)) as executor:
        futures = [executor.submit(query_single_shard, c, vector_str, query_text, top_k) for c in shards]
        for future in futures:
            rows, err = future.result()
            if err:
                errors.append(err)
            for row in rows:
                if row["id"] not in merged or row["score"] < merged[row["id"]]["score"]:
                    merged[row["id"]] = row

    final = sorted(merged.values(),
                   key=lambda x: (x["score"], -(x.get("scans") or 0), -(x.get("completeness") or 0.0)))[:top_k]
    out = []
    for row in final:
        r = {k: (float(v) if k in NUMERIC and v is not None else v) for k, v in row.items()}
        r.update(source="db", kind="food")
        r.pop("scans", None)
        r.pop("completeness", None)
        out.append(r)
    return out, errors
