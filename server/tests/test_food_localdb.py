import pytest

from app import config, food
from app.food import lookup, search

from .fooddb_helpers import FakeEncoder, build_foods_db


@pytest.fixture()
def local_db(tmp_path, monkeypatch):
    path = build_foods_db(tmp_path / "foods.db")
    monkeypatch.setattr(config, "FOOD_DB_PATH", str(path))
    monkeypatch.setattr(config, "FOOD_DB", "local")
    monkeypatch.setattr(search, "get_encoder", lambda model=None: FakeEncoder())
    search._meta_cache.clear()
    search._local.__dict__.clear()
    return path


def test_local_search_vector_and_text(local_db):
    rows, errors = search.search_foods("banana", top_k=3)
    assert errors == []
    assert rows[0]["id"] == "1" and rows[0]["name"] == "Banana"
    # stesso formato del backend TiDB
    assert set(rows[0]) == {"id", "name", "brand", "serving_size_g", "calories_100g", "protein_100g", "carbs_100g",
                            "fat_100g", "fiber_100g", "score", "source", "kind"}
    assert rows[0]["source"] == "db" and rows[0]["kind"] == "food" and isinstance(rows[0]["calories_100g"], float)
    assert len({r["id"] for r in rows}) == len(rows)

    by_brand, _ = search.search_foods("barilla", top_k=2)
    assert by_brand[0]["id"] == "3"
    accents, _ = search.search_foods("yogùrt", top_k=1)               # remove_diacritics
    assert accents[0]["id"] == "4"


def test_hamming_top_matches_brute_force(tmp_path):
    import numpy as np
    from app.food import localdb
    rng = np.random.default_rng(0)
    vecs = localdb.normalize(rng.standard_normal((70000, localdb.DIM)))      # più di un blocco di foods_bits
    conn = localdb.connect(tmp_path / "b.db")
    conn.executescript(localdb.SCHEMA)
    localdb.write_bits(conn, localdb.to_bits(vecs))
    index = localdb.read_bits(conn)
    assert index.shape == (70000, 6)
    q = localdb.to_bits(vecs[123])
    unpacked = np.unpackbits(localdb.to_bits(vecs), axis=1)
    expected = np.count_nonzero(unpacked != np.unpackbits(q), axis=1)
    top = localdb.hamming_top(index, q, 10)
    assert top[0] == 124                                                       # rowid = indice + 1
    assert list(expected[top - 1]) == sorted(expected)[:10]


def test_fts_words_never_pass_syntax():
    assert search.fts_words('Pasta "OR" NEAR( pasta') == ["pasta", "or", "near"]
    assert search.fts_words("Caffè d'orzo") == ["caffe", "orzo"]
    assert search.fts_words("Petto di pollo") == ["petto", "pollo"]               # niente parole vuote
    assert search.fts_words("di") == ["di"]                                      # se resta solo quella, si tiene
    assert search.fts_words("!!!") == []


def test_name_matches_beat_brand_matches(tmp_path, monkeypatch):
    foods = [
        {"id": "10", "name": "Burro", "brand": "Conad", "kcal": 747, "p": 0.7, "c": 0.6, "f": 82, "scans": 5000},
        {"id": "11", "name": "Burro di arachidi", "brand": None, "kcal": 617, "p": 25, "c": 12, "f": 50, "scans": 10},
        {"id": "12", "name": "Proteline", "brand": "Banana", "kcal": 480, "p": 30, "c": 50, "f": 10, "scans": 9000},
        {"id": "13", "name": "Banana muffin, banana", "brand": None, "kcal": 336, "p": 5, "c": 50, "f": 12, "scans": 20},
        {"id": "14", "name": "Banana", "brand": None, "kcal": 89, "p": 1.1, "c": 22.8, "f": 0.3, "scans": 1},
    ]
    monkeypatch.setattr(config, "FOOD_DB_PATH", str(build_foods_db(tmp_path / "f.db", foods)))
    monkeypatch.setattr(config, "FOOD_DB", "local")
    monkeypatch.setattr(search, "get_encoder", lambda model=None: FakeEncoder())
    search._local.__dict__.clear()
    assert [r["id"] for r in search.search_foods("burro di arachidi", top_k=2)[0]] == ["11", "10"]
    assert search.search_foods("banana", top_k=3)[0][0]["id"] == "14"          # nome identico, poi gli altri
    assert search.search_foods("banana", top_k=3)[0][2]["id"] == "12"          # la marca per ultima


def test_backend_choice(tmp_path, monkeypatch):
    path = tmp_path / "foods.db"
    monkeypatch.setattr(config, "FOOD_DB_PATH", str(path))
    monkeypatch.setattr(config, "FOOD_DB", "")
    monkeypatch.setattr(config, "TIDB_HOST", "")
    assert food.backend() == "local" and not food.db_ready()
    monkeypatch.setattr(config, "TIDB_HOST", "fake")
    assert food.backend() == "tidb" and food.db_ready()
    build_foods_db(path)
    assert food.backend() == "local" and food.db_ready()            # appena c'è foods.db si usa quello
    monkeypatch.setattr(config, "FOOD_DB", "tidb")
    assert food.backend() == "tidb"


def test_config_reports_local_db(client, local_db, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    cfg = client.get("/api/config").json()
    assert cfg["food_enabled"] is True and cfg["food_db"] == "local"
    assert {d["name"] for d in cfg["downloads"]} == {"foods_db", "exercise_images"}
    found = client.get("/api/food/search", params={"q": "mela"}).json()
    assert any(r["id"] == "2" for r in found["results"])


def test_missing_local_db_explains(client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr(config, "FOOD_DB_PATH", str(tmp_path / "nessuno.db"))
    r = client.post("/api/food/analyze", json={"query": "pasta"})
    assert r.status_code == 503 and "DB alimenti" in r.json()["detail"]


def test_lookup_researches_with_local_db(client, local_db, monkeypatch):
    """Server ripartito dopo una ricerca: l'id si ritrova ripetendo la ricerca sul DB locale."""
    from sqlmodel import Session
    from app.db import get_engine
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    lookup._rows.clear()
    with Session(get_engine()) as s:
        out = lookup.resolve(s, [lookup.ItemRef(ref_id="4", name="Yogurt greco", amount=150, amount_g=150)])
    assert out[0]["ref_id"] == "4" and out[0]["base_protein_100g"] == pytest.approx(9)
