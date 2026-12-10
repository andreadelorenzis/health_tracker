"""Client for LibreMeal, where the meals are logged now (the food module here is off).

Read only: the assistant and the coach use it, through the libremeal_* tools, to see what the user ate.
"""
import httpx

from . import config
from .errors import Unavailable


def enabled() -> bool:
    return bool(config.LIBREMEAL_URL)


def get(path: str, **params) -> dict:
    if not enabled():
        raise Unavailable("LibreMeal non è configurato (LIBREMEAL_URL nel file .env)")
    headers = {"Authorization": f"Bearer {config.LIBREMEAL_TOKEN}"} if config.LIBREMEAL_TOKEN else {}
    params = {k: v for k, v in params.items() if v is not None}
    try:
        r = httpx.get(f"{config.LIBREMEAL_URL}{path}", params=params, headers=headers, timeout=20)
    except httpx.HTTPError as e:
        raise Unavailable(f"LibreMeal non raggiungibile ({config.LIBREMEAL_URL}): {e}") from e
    if r.status_code >= 400:
        raise Unavailable(f"LibreMeal ha risposto {r.status_code}: {r.text[:300]}")
    return r.json()
