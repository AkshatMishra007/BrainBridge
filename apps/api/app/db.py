"""PostgreSQL access: explicit transactions, dict rows, and connections that are used again."""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

log = logging.getLogger("brainbridge")

_SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf8")
# What schema.sql creates. Comments are removed first, so that they are never mistaken for statements.
_STATEMENTS = re.sub(r"--.*", "", _SCHEMA)
_RELATIONS = re.findall(r"CREATE (?:TABLE|INDEX|UNIQUE INDEX) IF NOT EXISTS (\w+)", _STATEMENTS)
_COLUMNS = [
    (table, column) for table, added in re.findall(r"ALTER TABLE (\w+) (ADD COLUMN [^;]+);", _STATEMENTS)
    for column in re.findall(r"ADD COLUMN (\w+)", added)
]
_lock = threading.Lock()
_ready = False
_url: str | None = None


class DatabaseSetupError(RuntimeError):
    """The database cannot be used. The message says what to do and never contains the password."""


def database_url() -> str:
    """DATABASE_URL (or the Neon/Vercel POSTGRES_URL). Locally, falls back to an embedded PostgreSQL."""
    global _url
    if _url:
        return _url
    url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
    if not url:
        import pgserver  # dev-only dependency: embedded PostgreSQL with pgvector

        data_dir = os.environ.get("BRAINBRIDGE_PGDATA", str(Path(__file__).resolve().parents[1] / ".pgdata"))
        url = pgserver.get_server(data_dir, cleanup_mode=None).get_uri()
    _url = url
    return url


def connect() -> psycopg.Connection:
    return psycopg.connect(database_url(), row_factory=dict_row, autocommit=False, prepare_threshold=None)


def _place() -> str:
    info = conninfo_to_dict(database_url())
    return f"database '{info.get('dbname', '?')}' on {info.get('host', 'the default host')}:{info.get('port', 5432)}"


def _reject_planned_schema(conn: psycopg.Connection) -> None:
    """database/migrations holds a planned 22-table design with the same table names but different columns.
    Stop before changing anything if this database was created from it."""
    row = one(
        conn,
        """SELECT data_type FROM information_schema.columns
           WHERE table_schema = current_schema() AND table_name = 'organizations' AND column_name = 'id'""",
    )
    if row and row["data_type"] != "text":
        raise DatabaseSetupError(
            f"The {_place()} was created from the planned schema in database/migrations, which this API does not use. "
            "Nothing was changed. Point DATABASE_URL at an empty database and start again; the API creates its own tables. "
            "See database/README.md."
        )


def _is_up_to_date(conn: psycopg.Connection) -> bool:
    """True if every table, index and added column of schema.sql exists. Then the file is not applied again: even
    CREATE INDEX IF NOT EXISTS stops all writing to its table until the set-up ends, and hosts start copies of the API
    while others are serving people. Something new in schema.sql must therefore be a table, an index or an added column."""
    row = one(
        conn,
        """SELECT NOT EXISTS (SELECT unnest(%s::text[]) EXCEPT SELECT relname::text FROM pg_class WHERE relnamespace = current_schema()::regnamespace)
              AND NOT EXISTS (SELECT unnest(%s::text[]) EXCEPT SELECT table_name || '.' || column_name FROM information_schema.columns
                              WHERE table_schema = current_schema()) AS ok""",
        (_RELATIONS, [f"{table}.{column}" for table, column in _COLUMNS]),
    )
    return bool(row and row["ok"])


def ensure_ready() -> None:
    """Create the schema and seed demo data once per process. This is the only place that sets up the database."""
    global _ready
    if _ready:
        return
    with _lock:
        if _ready:
            return
        from .security import require_production_settings

        require_production_settings()  # first, so a wrongly configured server changes nothing
        for attempt in range(1, 6):
            try:
                _set_up()
                break
            except psycopg.errors.DeadlockDetected:
                # An update of the tables met somebody's writing. PostgreSQL has undone all of this attempt.
                if attempt == 5:
                    raise
                log.warning("Setting up the database met other work and is tried again.")
        _ready = True
    from .login_guard import check_configuration

    check_configuration()  # here rather than at start-up, because some hosts do not run start-up events
    _index_one_batch()


def _set_up() -> None:
    try:
        conn = connect()
    except psycopg.OperationalError as e:
        raise DatabaseSetupError(
            f"Could not connect to {_place()}. Check that PostgreSQL is running and that DATABASE_URL is right."
        ) from e
    with conn:  # one transaction: either everything below is applied or nothing is
        # The lock lets one process set up the database at a time and is released with the transaction.
        conn.execute("SELECT pg_advisory_xact_lock(424242)")
        _reject_planned_schema(conn)
        if not _is_up_to_date(conn):
            try:
                conn.execute(_SCHEMA)
            except psycopg.errors.DeadlockDetected:
                raise
            except psycopg.Error as e:
                raise DatabaseSetupError(
                    f"Could not apply apps/api/app/schema.sql to {_place()}: {str(e).splitlines()[0]}. Nothing was changed."
                ) from e
        from .disclosure import link_old_tasks
        from .embeddings import mark_unindexed_documents
        from .seed import seed_if_empty

        seed_if_empty(conn)
        link_old_tasks(conn)
        mark_unindexed_documents(conn)


def _index_one_batch() -> None:
    """Indexes a limited number of waiting documents after start-up. Runs outside the set-up lock and transaction,
    so other processes are not held up, and a problem here never stops the API from starting."""
    from .embeddings import index_missing_documents

    try:
        with tx() as conn:
            index_missing_documents(conn)
    except psycopg.Error as e:
        log.warning("Indexing at start-up was skipped: %s", type(e).__name__)


# Opening a connection takes several round trips to the database, and a new process on its side, so finished requests leave
# theirs for the next one. A connection carries nothing of the request before: its transaction has ended, and no code here
# changes settings of the session. There is no upper limit, so nobody waits for a connection; only a few are kept.
KEEP = 10
KEEP_SECONDS = 240
CHECK_AFTER = 5  # idle seconds after which a connection is tried before it is used, because the other side may have closed it
_idle: list[tuple[float, str, psycopg.Connection]] = []
_idle_lock = threading.Lock()


def _take() -> psycopg.Connection:
    url = database_url()
    while True:
        with _idle_lock:
            if not _idle:
                break
            since, of_url, conn = _idle.pop()  # the one used last
        idle = time.time() - since
        try:
            if of_url == url and not conn.closed and 0 <= idle < KEEP_SECONDS:
                if idle > CHECK_AFTER:
                    conn.autocommit = True
                    conn.execute("SELECT 1")
                    conn.autocommit = False
                return conn
        except psycopg.Error:
            pass
        conn.close()
    return connect()


def _give_back(conn: psycopg.Connection) -> None:
    conn.__dict__.pop("bb_names", None)  # see common.name_of
    if not conn.closed and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE:
        conn.autocommit = False
        with _idle_lock:
            if len(_idle) < KEEP:
                _idle.append((time.time(), database_url(), conn))
                return
    conn.close()


def close_idle() -> None:
    with _idle_lock:
        conns = [conn for _, _, conn in _idle]
        _idle.clear()
    for conn in conns:
        conn.close()


def _undo(conn: psycopg.Connection) -> None:
    try:
        conn.rollback()
    except psycopg.Error:
        pass  # the connection is gone, and the transaction with it
    if conn.broken or conn.closed:
        close_idle()  # the database has probably restarted, so the others are gone as well


@contextmanager
def tx() -> Iterator[psycopg.Connection]:
    """A transaction: commits on success, rolls back on any error."""
    ensure_ready()
    conn = _take()
    try:
        yield conn
        conn.commit()
    except BaseException:
        _undo(conn)
        raise
    finally:
        _give_back(conn)


@contextmanager
def read() -> Iterator[psycopg.Connection]:
    """For requests that only read. Leaves out the two round trips that begin and end a transaction. Nothing is lost by it:
    at PostgreSQL's usual isolation level, each query sees the latest committed data inside a transaction as well."""
    ensure_ready()
    conn = _take()
    try:
        conn.autocommit = True
        yield conn
    except BaseException:
        _undo(conn)
        raise
    finally:
        _give_back(conn)


def read_one(sql: str, params: Any = ()) -> dict | None:
    with read() as conn:
        return one(conn, sql, params)


def one(conn: psycopg.Connection, sql: str, params: Any = ()) -> dict | None:
    return conn.execute(sql, params).fetchone()


def all_(conn: psycopg.Connection, sql: str, params: Any = ()) -> list[dict]:
    return conn.execute(sql, params).fetchall()


def by(rows: list[dict], key: str) -> dict[Any, list[dict]]:
    """The rows of one query for many parents, sorted into a list for each parent."""
    out: dict[Any, list[dict]] = {}
    for row in rows:
        out.setdefault(row[key], []).append(row)
    return out


def jsonb(value: Any) -> Jsonb:
    return Jsonb(value)
