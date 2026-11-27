"""Tracking dei pasti: ricerca alimenti (catalogo personale + DB alimenti locale o TiDB) e parsing con Gemini."""
from .. import config


def log(msg: str) -> None:
    """Riga nei log del container. Non solleva mai: una console senza UTF-8 (es. Windows con l'output rediretto)
    non deve fermare un'analisi a metà per un'emoji."""
    try:
        print(msg, flush=True)
    except Exception:
        try:
            print(msg.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:
            pass


def backend() -> str:
    """'local' (foods.db) o 'tidb'. Senza FOOD_DB: locale se foods.db c'è, TiDB se configurato, altrimenti locale."""
    if config.FOOD_DB in ("local", "tidb"):
        return config.FOOD_DB
    if config.food_db_path().exists() or not config.TIDB_HOST:
        return "local"
    return "tidb"


def db_ready() -> bool:
    """Il DB alimenti si può interrogare. foods.db compare solo a download completo e verificato (assets.py)."""
    return bool(config.TIDB_HOST) if backend() == "tidb" else config.food_db_path().exists()


def enabled() -> bool:
    return bool(config.GEMINI_API_KEY) and db_ready()
