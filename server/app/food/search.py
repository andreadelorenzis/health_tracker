"""Food search in the local food DB (foods.db, see localdb.py).

Vector search + full-text search on name and brand, merged by id. Embeddings are computed with fastembed (ONNX,
no torch) using the model written in the DB's meta table.
"""
import json
import re
import threading

import numpy as np

from .. import config
from . import localdb

NUMERIC = ("calories_100g", "protein_100g", "carbs_100g", "fat_100g", "fiber_100g", "score", "completeness")
TEXT_SCORE = 0.001             # full-text results come before vector-only ones
CANDIDATES = 200               # candidates of the binary KNN, then re-ranked by cosine on the int8 vectors
EXACT_CANDIDATES = 200         # names with all the words, among which to look for those identical to the query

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
    return local_meta().get("embedding_model", localdb.EMBEDDING_MODEL)


def search_foods(query_text: str, top_k: int = 5) -> tuple[list[dict], list[str]]:
    """Returns (best results, errors)."""
    rows, errors = _search_local(query_text, top_k)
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


# ---------- local DB ----------

_local = threading.local()
_meta_cache: dict[str, dict] = {}
_bits_cache: dict[str, np.ndarray] = {}
_bits_lock = threading.Lock()


def bits_index() -> np.ndarray:
    """Binary vectors of the whole DB in memory (loaded once: about 150 MB for 3 M foods)."""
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
    """Embedding model and index in memory ready before the first search."""
    get_encoder()
    bits_index()


def _local_conn():
    path = str(config.food_db_path())
    if getattr(_local, "path", None) != path:
        _local.conn = localdb.connect(path, readonly=True)
        # bigger page cache: full-text index and frequently used rows stay in memory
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


# words too common for full-text search: they distinguish nothing and force reading millions of rows
STOPWORDS = frozenset(
    "a ad al alla alle allo ai agli col con d da dal dalla dai de dei del della delle dello degli di e ed il in "
    "i gli la le lo l per senza su sul sulla un una uno o "
    "and the of with in for au aux et la le les des du en mit und der die das von".split())


def fts_words(text: str) -> list[str]:
    """Query words, without accents, repetitions and stopwords: they go in quotes (no FTS5 syntax
    from the user). If only stopwords remain, those are kept."""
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

        # vector: Hamming KNN on the bits (in memory), then cosine on the candidates' int8 vectors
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

        # full-text: first names with all the words (identical ones on top), then those with some, then the brand
        if words := fts_words(query_text):
            exact = " ".join(words)
            text_rows = []
            for rank, (column, joiner) in enumerate((("name", " AND "), ("name", " OR "), ("brand", " OR "))):
                if rank == 1 and len(words) == 1:
                    continue                                      # with a single word AND and OR are the same
                q = joiner.join(f'"{w}"' for w in words)
                # more candidates for names with all the words, so identical ones are not lost among thousands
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
