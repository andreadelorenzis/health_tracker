from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from . import config

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        if config.DB_URL.startswith("sqlite:///"):
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _engine = create_engine(config.DB_URL, connect_args={"check_same_thread": False})

        @event.listens_for(_engine, "connect")
        def _pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        from . import models  # noqa: F401  (registra le tabelle)
        SQLModel.metadata.create_all(_engine)
    return _engine


def reset_engine(url: str | None = None):
    """Usato dai test per puntare a un DB diverso."""
    global _engine
    if url:
        config.DB_URL = url
    _engine = None


def get_session():
    with Session(get_engine()) as session:
        yield session
