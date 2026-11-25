"""Un foods.db minuscolo e un encoder finto (niente modelli da scaricare) per i test del DB alimenti locale."""
import json
import re
import zlib

import numpy as np

from app.food import localdb

FOODS = [
    {"id": "1", "name": "Banana", "brand": None, "kcal": 89, "p": 1.1, "c": 22.8, "f": 0.3, "scans": 50},
    {"id": "2", "name": "Mela golden", "brand": None, "kcal": 52, "p": 0.3, "c": 14, "f": 0.2, "scans": 30},
    {"id": "3", "name": "Spaghetti n.5", "brand": "Barilla", "kcal": 359, "p": 12.5, "c": 71, "f": 2, "scans": 900},
    {"id": "4", "name": "Yogurt greco", "brand": "Fage", "kcal": 97, "p": 9, "c": 3.9, "f": 5, "scans": 400},
]


class FakeEncoder:
    """Ogni parola accende una dimensione: testi con parole in comune hanno vettori vicini."""

    def embed(self, texts, batch_size=None):
        for t in texts:
            v = np.zeros(localdb.DIM, dtype=np.float32)
            for w in re.findall(r"\w+", t.lower()):
                v[zlib.crc32(w.encode()) % localdb.DIM] += 1.0
            v[0] += 0.01                                   # mai il vettore nullo
            yield v


def build_foods_db(path, foods=FOODS):
    conn = localdb.connect(path)
    conn.executescript(localdb.SCHEMA)
    enc = FakeEncoder()
    texts = [f"{f['brand'] or ''} {f['name']}".strip() for f in foods]
    vecs = localdb.normalize(np.array(list(enc.embed(texts))))
    for i, (f, v) in enumerate(zip(foods, vecs), start=1):
        conn.execute("INSERT INTO foods VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (i, f["id"], f["name"], f["brand"], None, f["kcal"], f["p"], f["c"], f["f"], 0.0,
                      f["scans"], 0.9, localdb.to_int8(v).tobytes()))
    localdb.write_bits(conn, localdb.to_bits(vecs))
    conn.execute("INSERT INTO foods_fts(foods_fts) VALUES ('rebuild')")
    conn.executemany("INSERT INTO meta VALUES (?, ?)", [("version", json.dumps("20261125")),
                                                         ("embedding_model", json.dumps("fake"))])
    conn.commit()
    conn.close()
    return path
