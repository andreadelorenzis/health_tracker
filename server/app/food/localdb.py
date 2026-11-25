"""Formato di foods.db, il DB alimenti locale (alternativo a TiDB).

Lo usano sia il server (ricerca) sia scripts/food_db/build_food_db.py (creazione), così schema e quantizzazione
dei vettori restano gli stessi da tutte e due le parti.

- foods: una riga per alimento (rowid 1..N senza buchi, id testuale = barcode OFF o fdcId), con il vettore int8
  per il riordino col coseno.
- foods_bits: i vettori binari (segni, 48 byte per alimento) in blocchi contigui di BITS_CHUNK righe, in ordine di
  rowid. Il server li carica in memoria una volta (circa 150 MB per 3 M alimenti) e fa il KNN di Hamming con numpy:
  non dipende dalla velocità del disco (su Docker Desktop la cartella montata da Windows è lenta).
- foods_fts: FTS5 su name e brand (external content su foods).
- meta: chiave/valore (version, embedding_model, conteggi...).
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
    """Vettori normalizzati -> int8 (per il riordino col coseno)."""
    return np.clip(np.rint(v * 127.0), -127, 127).astype(np.int8)


def to_bits(v: np.ndarray) -> np.ndarray:
    """Vettori -> 48 byte di segni (per il KNN di Hamming)."""
    return np.packbits(v > 0, axis=-1)


def write_bits(conn: sqlite3.Connection, bits: np.ndarray):
    """Tutti i vettori binari (N x 48 uint8, riga i = rowid i+1) in blocchi contigui."""
    for chunk, start in enumerate(range(0, len(bits), BITS_CHUNK)):
        conn.execute("INSERT INTO foods_bits VALUES (?, ?)", (chunk, bits[start:start + BITS_CHUNK].tobytes()))


def read_bits(conn: sqlite3.Connection) -> np.ndarray:
    """N x 6 uint64 (48 byte per riga), riga i = rowid i+1."""
    data = b"".join(r[0] for r in conn.execute("SELECT data FROM foods_bits ORDER BY chunk"))
    return np.frombuffer(data, dtype=np.uint8).reshape(-1, BITS_BYTES).view(np.uint64)


def hamming_top(index: np.ndarray, query_bits: np.ndarray, k: int) -> np.ndarray:
    """Rowid dei k vettori più vicini (distanza di Hamming), dal più vicino."""
    q = np.ascontiguousarray(query_bits, dtype=np.uint8).reshape(-1).view(np.uint64)
    dist = np.bitwise_count(index ^ q).sum(axis=1, dtype=np.uint16)
    k = min(k, len(dist))
    top = np.argpartition(dist, k - 1)[:k]
    return top[np.argsort(dist[top], kind="stable")] + 1


def connect(path, readonly: bool = False) -> sqlite3.Connection:
    uri = f"file:{path}?mode=ro" if readonly else f"file:{path}"
    return sqlite3.connect(uri, uri=True, check_same_thread=False)
