"""Execution of SELECTs written by the model, read-only guaranteed at several levels.

1. separate SQLite connection opened with mode=ro (the file is not writable from this connection)
2. PRAGMA query_only
3. authorizer: only SELECT/READ/functions; no ATTACH, PRAGMA, writes, load_extension
4. a single statement, starting with SELECT or WITH
5. timeout and row limit
"""
import re
import sqlite3
import time
from pathlib import Path

from .. import config

MAX_ROWS = 200
TIMEOUT_S = 3.0
MAX_CELL = 500                                   # characters per cell (JSON columns can be huge)

_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
            getattr(sqlite3, "SQLITE_RECURSIVE", 33)}      # WITH RECURSIVE
_BLOCKED_FUNCS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}
# assistant internal tables: the chat must not read its own logs/snapshots
_HIDDEN_TABLES = {"agentmessage", "agentaction", "agentconversation", "setting", "progressmedia"}


class SqlRejected(Exception):
    pass


def db_path() -> Path:
    if not config.DB_URL.startswith("sqlite:///"):
        raise SqlRejected("query_sql funziona solo con SQLite")
    return Path(config.DB_URL.removeprefix("sqlite:///"))


def _authorizer(action, arg1, arg2, _db, _trigger):
    if action not in _ALLOWED:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _BLOCKED_FUNCS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_READ and (arg1 or "").lower() in _HIDDEN_TABLES:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def check_sql(sql: str) -> str:
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise SqlRejected("Query vuota")
    no_strings = re.sub(r"'(?:[^']|'')*'", "''", sql)
    if ";" in no_strings:
        raise SqlRejected("Una sola istruzione per volta")
    if not re.match(r"(?is)^\s*(select|with)\b", no_strings):
        raise SqlRejected("Sono ammesse solo SELECT (o WITH ... SELECT)")
    return sql


def run_select(sql: str, max_rows: int = MAX_ROWS) -> dict:
    sql = check_sql(sql)
    path = db_path()
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.set_authorizer(_authorizer)
        deadline = time.monotonic() + TIMEOUT_S
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        try:
            cur = conn.execute(sql)
            rows = cur.fetchmany(max_rows + 1)
        except sqlite3.Error as e:
            if "interrupted" in str(e):
                raise SqlRejected(f"Query interrotta: più di {TIMEOUT_S:g} s") from e
            if "not authorized" in str(e) or "prohibited" in str(e):
                raise SqlRejected("Operazione non permessa: solo lettura delle tabelle dati") from e
            raise SqlRejected(f"Errore SQL: {e}") from e
        cols = [d[0] for d in cur.description or []]
    finally:
        conn.close()

    def cell(v):
        if isinstance(v, bytes):
            return f"<{len(v)} byte>"
        if isinstance(v, str) and len(v) > MAX_CELL:
            return v[:MAX_CELL] + "…"
        return v
    return {"columns": cols, "rows": [[cell(v) for v in r] for r in rows[:max_rows]],
            "row_count": min(len(rows), max_rows), "truncated": len(rows) > max_rows}
