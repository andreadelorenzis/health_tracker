"""Meal tracking: food search (personal catalog + local food DB) and parsing with a language model."""
from .. import config


def log(msg: str) -> None:
    """Line in the container logs. Never raises: a console without UTF-8 (e.g. Windows with redirected output)
    must not stop an analysis halfway because of an emoji."""
    try:
        print(msg, flush=True)
    except Exception:
        try:
            print(msg.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:
            pass


def db_ready() -> bool:
    """The food DB can be queried. foods.db appears only once fully downloaded and verified (assets.py)."""
    return config.food_db_path().exists()


def enabled() -> bool:
    from .model import problem
    return db_ready() and problem() is None
