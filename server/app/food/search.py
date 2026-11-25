"""Ricerca alimenti: DB locale (foods.db, vedi localdb.py) oppure shard TiDB, scelti con FOOD_DB.

Tutte e due fanno ricerca vettoriale + full-text su nome e marca e restituiscono le righe nello stesso formato.
Gli embedding si calcolano con fastembed (ONNX, senza torch): per TiDB con all-MiniLM-L6-v2, il modello con
cui sono stati calcolati i suoi vettori; per il DB locale con il modello scritto nella sua tabella meta.
"""
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .. import config
from . import localdb

TIDB_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
COLUMNS = "id, name, brand, serving_size_g, calories_100g, protein_100g, carbs_100g, fat_100g, fiber_100g, scans, completeness"
NUMERIC = ("calories_100g", "protein_100g", "carbs_100g", "fat_100g", "fiber_100g", "score", "completeness")
TEXT_SCORE = 0.001             # i risultati full-text vengono prima di quelli solo vettoriali (come su TiDB)
CANDIDATES = 200               # candidati del KNN binario, poi riordinati col coseno sugli int8
EXACT_CANDIDATES = 200         # nomi con tutte le parole tra cui cercare quelli identici alla query

_encoders: dict[str, object] = {}
_encoder_lock = threading.Lock()


def get_encoder(model: str | None = None):
    model = model or encoder_model()
    with _encoder_lock:
        if model not in _encoders:
            from fastembed import TextEmbedding
            print(f"Loading embedding model {model}...")
            _encoders[model] = TextEmbedding(model)
    return _encoders[model]


def encoder_model() -> str:
    from . import backend
    return local_meta().get("embedding_model", localdb.EMBEDDING_MODEL) if backend() == "local" else TIDB_MODEL


def search_foods(query_text: str, top_k: int = 5) -> tuple[list[dict], list[str]]:
    """Restituisce (migliori risultati, errori)."""
    from . import backend
    rows, errors = (_search_local if backend() == "local" else _search_tidb)(query_text, top_k)
    final = sorted(rows, key=lambda x: (x["score"], -(x.get("scans") or 0), -(x.get("completeness") or 0.0)))[:top_k]
    out = []
    for row in final:
        r = {k: (float(v) if k in NUMERIC and v is not None else v) for k, v in row.items()}
        r.update(source="db", kind="food")
        r.pop("scans", None)
        r.pop("completeness", None)
        out.append(r)
    return out, errors


def _merge(merged: dict, rows):
    for row in rows:
        if row["id"] not in merged or row["score"] < merged[row["id"]]["score"]:
            merged[row["id"]] = row


# ---------- DB locale ----------

_local = threading.local()
_meta_cache: dict[str, dict] = {}
_bits_cache: dict[str, np.ndarray] = {}
_bits_lock = threading.Lock()


def bits_index() -> np.ndarray:
    """Vettori binari di tutto il DB in memoria (caricati una volta: circa 150 MB per 3 M alimenti)."""
    path = str(config.food_db_path())
    with _bits_lock:
        if path not in _bits_cache:
            conn = localdb.connect(path, readonly=True)
            try:
                _bits_cache[path] = localdb.read_bits(conn)
            finally:
                conn.close()
        return _bits_cache[path]


def warmup():
    """Modello di embedding e indice in memoria pronti prima della prima ricerca."""
    from . import backend
    get_encoder()
    if backend() == "local":
        bits_index()


def _local_conn():
    path = str(config.food_db_path())
    if getattr(_local, "path", None) != path:
        _local.conn = localdb.connect(path, readonly=True)
        # cache di pagine più grande: indice full-text e righe usate spesso restano in memoria
        _local.conn.execute("PRAGMA cache_size = -65536")
        _local.path = path
    return _local.conn


def local_meta() -> dict:
    path = str(config.food_db_path())
    if path not in _meta_cache:
        conn = localdb.connect(path, readonly=True)
        try:
            _meta_cache[path] = {k: json.loads(v) for k, v in conn.execute("SELECT key, value FROM meta")}
        finally:
            conn.close()
    return _meta_cache[path]


# parole troppo comuni per la ricerca full-text: non distinguono niente e costringono a leggere milioni di righe
STOPWORDS = frozenset(
    "a ad al alla alle allo ai agli col con d da dal dalla dai de dei del della delle dello degli di e ed il in "
    "i gli la le lo l per senza su sul sulla un una uno o "
    "and the of with in for au aux et la le les des du en mit und der die das von".split())


def fts_words(text: str) -> list[str]:
    """Parole della query, senza accenti, ripetizioni e parole vuote: vanno tra virgolette (niente sintassi FTS5
    dall'utente). Se restano solo parole vuote si tengono quelle."""
    import unicodedata
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    words = list(dict.fromkeys(re.findall(r"\w+", plain)))
    return [w for w in words if w not in STOPWORDS] or words


def _search_local(query_text: str, top_k: int) -> tuple[list[dict], list[str]]:
    try:
        conn = _local_conn()
        qv = localdb.normalize(np.array(list(get_encoder().embed([query_text])), dtype=np.float32))[0]
        cols = "f.rowid, f.id, f.name, f.brand, f.serving_size_g, f.calories_100g, f.protein_100g, " \
               "f.carbs_100g, f.fat_100g, f.fiber_100g, f.scans, f.completeness"
        names = [c.split(".")[1] for c in cols.split(", ")]
        merged: dict = {}

        # vettoriale: KNN di Hamming sui bit (in memoria), poi coseno sui vettori int8 dei candidati
        ids = localdb.hamming_top(bits_index(), localdb.to_bits(qv), max(CANDIDATES, top_k)).tolist()
        if ids:
            marks = ",".join("?" * len(ids))
            cand = conn.execute(f"SELECT {cols}, f.embedding FROM foods f WHERE f.rowid IN ({marks})", ids).fetchall()
            vecs = np.frombuffer(b"".join(r[-1] for r in cand), dtype=np.int8).reshape(len(cand), -1)
            vecs = vecs.astype(np.float32)
            cos = vecs @ qv / np.maximum(np.linalg.norm(vecs, axis=1), 1e-12)
            rows = [dict(zip(names, r[:-1]), score=float(1.0 - c)) for r, c in zip(cand, cos)]
            rows.sort(key=lambda x: (x["score"], -(x["scans"] or 0), -(x["completeness"] or 0.0)))
            _merge(merged, rows[:top_k])

        # full-text: prima i nomi con tutte le parole (identici in testa), poi quelli con alcune, poi la marca
        if words := fts_words(query_text):
            exact = " ".join(words)
            text_rows = []
            for rank, (column, joiner) in enumerate((("name", " AND "), ("name", " OR "), ("brand", " OR "))):
                if rank == 1 and len(words) == 1:
                    continue                                      # con una parola AND e OR coincidono
                q = joiner.join(f'"{w}"' for w in words)
                # per i nomi con tutte le parole più candidati, così quelli identici non si perdono tra migliaia
                found = conn.execute(
                    f"SELECT {cols} FROM foods_fts JOIN foods f ON f.rowid = foods_fts.rowid "
                    f"WHERE foods_fts MATCH ? ORDER BY bm25(foods_fts), f.scans DESC LIMIT ?",
                    (f"{column} : ({q})", EXACT_CANDIDATES if rank == 0 else top_k)).fetchall()
                rows = [dict(zip(names, r)) for r in found]
                if rank == 0:
                    same = [r for r in rows if " ".join(fts_words(r["name"] or "")) == exact]
                    same.sort(key=lambda r: (-(r["scans"] or 0), -(r["completeness"] or 0.0)))
                    text_rows += [{**r, "score": TEXT_SCORE / 2 + i * 1e-6} for i, r in enumerate(same[:top_k])]
                    rows = [r for r in rows if r not in same][:top_k]
                text_rows += [{**r, "score": TEXT_SCORE * (rank + 1) + i * 1e-6} for i, r in enumerate(rows)]
            _merge(merged, text_rows)
        for row in merged.values():
            row.pop("rowid", None)
        return list(merged.values()), []
    except Exception as e:
        return [], [f"foods.db: {e}"]


# ---------- TiDB ----------

def shard_configs() -> list[dict]:
    return [{"host": config.TIDB_HOST, "user": config.TIDB_USER, "password": config.TIDB_PASSWORD,
             "database": f"db{i}"} for i in range(1, config.TIDB_SHARDS + 1)]


def query_single_shard(db_config: dict, vector_str: str, query_text: str, top_k: int) -> tuple[list[dict], str | None]:
    import pymysql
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


def _search_tidb(query_text: str, top_k: int) -> tuple[list[dict], list[str]]:
    query_vector = next(iter(get_encoder(TIDB_MODEL).embed([query_text])))
    vector_str = f"[{','.join(map(str, query_vector.tolist()))}]"

    shards = shard_configs()
    merged, errors = {}, []
    with ThreadPoolExecutor(max_workers=len(shards)) as executor:
        futures = [executor.submit(query_single_shard, c, vector_str, query_text, top_k) for c in shards]
        for future in futures:
            rows, err = future.result()
            if err:
                errors.append(err)
            _merge(merged, rows)
    return list(merged.values()), errors
