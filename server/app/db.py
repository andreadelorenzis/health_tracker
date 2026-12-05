from sqlalchemy import event, inspect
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

        from . import models  # noqa: F401  (registers the tables)
        from .healthdata import models as _health_models  # noqa: F401
        from .gym import models as _gym_models  # noqa: F401
        new_catalog = not inspect(_engine).has_table("catalogitem")
        SQLModel.metadata.create_all(_engine)
        _add_missing_columns(_engine)
        _fix_data(_engine)
        if new_catalog:
            from .food.catalog import seed_catalog
            with Session(_engine) as s:
                seed_catalog(s)
        from .gym.exercises import seed_exercises
        from .gym.service import promote_linked_runs
        with Session(_engine) as s:
            seed_exercises(s)                    # adds only the missing ones
            promote_linked_runs(s)
    return _engine


def _add_missing_columns(engine):
    """Minimal migration: create_all does not add columns to existing tables, so we do it."""
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = col.type.compile(engine.dialect)
                default = col.default.arg if col.default is not None and not callable(col.default.arg) else None
                extra = f" NOT NULL DEFAULT {int(default) if isinstance(default, bool) else repr(default)}"                     if default is not None else ""
                conn.exec_driver_sql(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}{extra}')


_DATA_FIXES = (
    # foods counted in pieces saved as «1 g (≈118 g)»: they were «1 pz» (same rule as service.normalize_unit)
    "UPDATE mealitem SET unit = 'pz' WHERE kind = 'food' AND unit = 'g' AND estimated_amount = 1 "
    "AND amount > 0 AND amount <= 20 AND abs(amount - amount_g) > 0.5",
    # catalog names and units without trailing spaces («L-teanina »): CatalogIn now strips them too
    "UPDATE catalogitem SET name = trim(name), default_unit = trim(default_unit) "
    "WHERE name != trim(name) OR default_unit != trim(default_unit)",
    # the single snack became three (morning, afternoon, evening): the old ones were all afternoon
    "UPDATE meal SET meal_type = 'spuntino pomeriggio' WHERE meal_type = 'spuntino'",
    "UPDATE savedmeal SET meal_type = 'spuntino pomeriggio' WHERE meal_type = 'spuntino'",
)


def _fix_data(engine):
    """One-off data fixes, idempotent: re-run at every startup they change nothing anymore."""
    with engine.begin() as conn:
        for sql in _DATA_FIXES:
            conn.exec_driver_sql(sql)


def reset_engine(url: str | None = None):
    """Used by tests to point to a different DB."""
    global _engine
    if url:
        config.DB_URL = url
    _engine = None


def get_session():
    with Session(get_engine()) as session:
        yield session
