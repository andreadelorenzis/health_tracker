"""Tracking dei pasti: ricerca alimenti (catalogo personale + TiDB) e parsing con Gemini."""
from .. import config


def enabled() -> bool:
    return bool(config.GEMINI_API_KEY and config.TIDB_HOST)
