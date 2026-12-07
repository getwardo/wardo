"""Connections to Postgres: a small pool (the service is the only one using its database).

- `with db.conn() as c:`: autocommit connection (reads, or writing a single row).
- `with db.tx() as c:`: a transaction, committed at the end of the block, rolled back if an exception leaves it. No
  model or API call inside the block: read, call, then write in one transaction.
- `with db.advisory_lock(key) as ok:`: session advisory lock, on a dedicated connection (outside the pool) held
  during the whole work; released at the end of the block (or if the process dies: the connection closes).

The pool is created at first use and closed when the program exits (`close()`, also registered with atexit).
"""
import atexit
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import Any, cast

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ..settings import settings

Conn = psycopg.Connection[dict[str, Any]]

# Threads: background loop, Telegram, archive, API, bank import; each holds at most 2 or 3 connections at a time
# (its connection + the model usage counting, a calendar proposal...). Beyond, wait (TIMEOUT).
MIN_SIZE, MAX_SIZE = 1, 10
TIMEOUT = 30  # s waiting for a free connection (or for Postgres) before PoolTimeout ("transient" error)

_pool: ConnectionPool | None = None
_dsn: str | None = None  # a database other than the settings' one (tests)
_lock = threading.Lock()


def dsn() -> str:
    return _dsn or settings.DATABASE_URL


def use(url: str | None) -> None:
    """Switches database (tests: throwaway database); None goes back to the settings' one. Closes the current pool."""
    global _dsn
    close()
    _dsn = url


def _get() -> ConnectionPool:
    global _pool
    with _lock:
        if _pool is None:
            pool = ConnectionPool(dsn(), min_size=MIN_SIZE, max_size=MAX_SIZE, timeout=TIMEOUT, open=False,
                                  kwargs={"autocommit": True, "row_factory": dict_row},
                                  check=ConnectionPool.check_connection, name="assistant")
            pool.open()
            _pool = pool
        return _pool


def close() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close(timeout=5)
            _pool = None


atexit.register(close)


@contextmanager
def conn() -> Iterator[Conn]:
    """Pool connection, in autocommit."""
    with _get().connection() as c:
        yield cast(Conn, c)


@contextmanager
def tx() -> Iterator[Conn]:
    """Transaction: all or nothing. A `with c.transaction():` inside the block makes a savepoint."""
    with conn() as c, c.transaction():
        yield c


def connect_direct() -> Conn:
    """Connection outside the pool (session locks, migrations): to be closed by the caller (`with`)."""
    return psycopg.connect(dsn(), autocommit=True, row_factory=dict_row)


@contextmanager
def advisory_lock(key: int) -> Iterator[bool]:
    """Tries to take the advisory lock `key`; ok=False if someone else holds it. The dedicated connection
    stays open during the whole block: it is the one holding the lock."""
    with connect_direct() as c:
        ok = bool(c.execute("SELECT pg_try_advisory_lock(%s) AS ok", (key,)).fetchone()["ok"])
        try:
            yield ok
        finally:
            if ok and not c.closed:
                with suppress(psycopg.Error):  # connection lost: the lock is already released
                    c.execute("SELECT pg_advisory_unlock(%s)", (key,))
