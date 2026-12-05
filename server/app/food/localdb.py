"""Format of foods.db, the local food DB.

Used both by the server (search) and by scripts/food_db/build_food_db.py (creation), so schema and vector
quantization stay the same on both sides.

- foods: one row per food (rowid 1..N without gaps, text id = OFF barcode or fdcId), with the int8 vector
  for cosine re-ranking.
- foods_bits: the binary vectors (signs, 48 bytes per food) in contiguous chunks of BITS_CHUNK rows, in rowid
  order. The server loads them into memory once (about 150 MB for 3 M foods) and does the Hamming KNN with numpy:
  it does not depend on disk speed (on Docker Desktop the folder mounted from Windows is slow).
- foods_fts: FTS5 on name and brand (external content on foods).
- meta: key/value (version, embedding_model, counts...).
"""
import sqlite3

import numpy as np

DIM = 384
BITS_BYTES = DIM // 8
BITS_CHUNK = 65536
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE foods (
    rowid INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    brand TEXT,
    serving_size_g TEXT,
    calories_100g REAL, protein_100g REAL, carbs_100g REAL, fat_100g REAL, fiber_100g REAL,
    scans INTEGER NOT NULL DEFAULT 0,
    completeness REAL NOT NULL DEFAULT 0,
    embedding BLOB NOT NULL
);
CREATE TABLE foods_bits (chunk INTEGER PRIMARY KEY, data BLOB NOT NULL);
CREATE VIRTUAL TABLE foods_fts USING fts5(name, brand, content='foods', content_rowid='rowid',
                                          tokenize='unicode61 remove_diacritics 2');
"""


def normalize(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, 1e-12)


def to_int8(v: np.ndarray) -> np.ndarray:
    """Normalized vectors -> int8 (for cosine re-ranking)."""
    return np.clip(np.rint(v * 127.0), -127, 127).astype(np.int8)


def to_bits(v: np.ndarray) -> np.ndarray:
    """Vectors -> 48 bytes of signs (for the Hamming KNN)."""
    return np.packbits(v > 0, axis=-1)


def write_bits(conn: sqlite3.Connection, bits: np.ndarray):
    """All the binary vectors (N x 48 uint8, row i = rowid i+1) in contiguous chunks."""
    for chunk, start in enumerate(range(0, len(bits), BITS_CHUNK)):
        conn.execute("INSERT INTO foods_bits VALUES (?, ?)", (chunk, bits[start:start + BITS_CHUNK].tobytes()))


def read_bits(conn: sqlite3.Connection) -> np.ndarray:
    """N x 6 uint64 (48 bytes per row), row i = rowid i+1."""
    data = b"".join(r[0] for r in conn.execute("SELECT data FROM foods_bits ORDER BY chunk"))
    return np.frombuffer(data, dtype=np.uint8).reshape(-1, BITS_BYTES).view(np.uint64)


def hamming_top(index: np.ndarray, query_bits: np.ndarray, k: int) -> np.ndarray:
    """Rowids of the k nearest vectors (Hamming distance), nearest first."""
    q = np.ascontiguousarray(query_bits, dtype=np.uint8).reshape(-1).view(np.uint64)
    dist = np.bitwise_count(index ^ q).sum(axis=1, dtype=np.uint16)
    k = min(k, len(dist))
    top = np.argpartition(dist, k - 1)[:k]
    return top[np.argsort(dist[top], kind="stable")] + 1


def connect(path, readonly: bool = False) -> sqlite3.Connection:
    uri = f"file:{path}?mode=ro" if readonly else f"file:{path}"
    return sqlite3.connect(uri, uri=True, check_same_thread=False)
