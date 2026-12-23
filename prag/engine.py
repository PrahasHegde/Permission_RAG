"""SQLite or PostgreSQL behind one small interface.

SQL is written once, with `?` placeholders and only what both databases understand.
Write transactions are serialized on both: the audit chain and version numbers depend on it.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Iterator

from .errors import SetupError

log = logging.getLogger("prag.engine")

# Advisory lock numbers. A thread holding APP may take AUDIT, never the other way round.
APP, AUDIT, STARTUP = 7301, 7302, 7303


def is_postgres(target: Path | str) -> bool:
    return str(target).startswith(("postgres://", "postgresql://"))


def make_engine(target: Path | str, lock: int) -> "SqliteEngine | PostgresEngine":
    return PostgresEngine(str(target), lock) if is_postgres(target) else SqliteEngine(target)


class SqliteEngine:
    postgres = False

    def __init__(self, path: Path | str):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connection(self) -> Iterator[Any]:
        with closing(sqlite3.connect(self.path, isolation_level=None, timeout=30)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    @contextmanager
    def startup_lock(self) -> Iterator[None]:
        yield  # one process per storage folder


class PostgresEngine:
    postgres = True

    def __init__(self, url: str, lock: int):
        import psycopg
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        self.lock, self.url = lock, url
        # Small pool that survives a paused serverless function: connections are checked before use.
        # Client-side parameters and no prepared statements, so transaction poolers (PgBouncer) work.
        self.pool = ConnectionPool(url, min_size=0, max_size=4, max_idle=60, timeout=20, open=True, check=ConnectionPool.check_connection,
                                   kwargs={"autocommit": True, "row_factory": dict_row, "cursor_factory": psycopg.ClientCursor,
                                           "prepare_threshold": None, "connect_timeout": 10})

    def check(self) -> None:
        """One direct attempt, because the pool would keep trying for 20 seconds and then hide the reason."""
        import psycopg

        try:
            psycopg.connect(self.url, connect_timeout=10).close()
        except psycopg.Error as e:
            log.error("can't connect to the database: %s", e)
            raise SetupError("The database can't be reached. Check DATABASE_URL and that the database is running. "
                             "The server's log has the details.") from e

    @contextmanager
    def connection(self) -> Iterator["_PgConnection"]:
        with self.pool.connection() as conn:
            yield _PgConnection(conn)

    @contextmanager
    def _locked(self, lock: int) -> Iterator["_PgConnection"]:
        with self.pool.connection() as conn, conn.transaction():
            # The idle limit frees the lock if the function is frozen in the middle of a transaction.
            conn.execute("SET LOCAL lock_timeout = '30s'; SET LOCAL idle_in_transaction_session_timeout = '60s'")
            conn.execute(f"SELECT pg_advisory_xact_lock({lock})")
            yield _PgConnection(conn)

    def transaction(self):
        return self._locked(self.lock)

    @contextmanager
    def startup_lock(self) -> Iterator[None]:
        """Several instances may start at once; only one may fill an empty database."""
        with self._locked(STARTUP):
            yield


class _PgConnection:
    def __init__(self, conn: Any):
        self._conn = conn

    def execute(self, sql: str, args: Any = ()) -> Any:
        if not args:
            return self._conn.execute(sql)
        clean = [a.replace("\x00", "") if isinstance(a, str) else a for a in args]  # PostgreSQL text can't hold NUL
        return self._conn.execute(sql.replace("%", "%%").replace("?", "%s"), clean)
