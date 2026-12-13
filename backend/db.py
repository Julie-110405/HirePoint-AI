"""PostgreSQL connection pool and small query helpers."""
import os
from contextlib import contextmanager
from contextvars import ContextVar

import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

_pool = None
_transaction = ContextVar("hirepoint_transaction", default=None)

# Errors that mean "this connection is dead" (Railway's proxy closes idle connections).
_DEAD = (psycopg2.OperationalError, psycopg2.InterfaceError)


def _get_pool():
    global _pool
    if _pool is None:
        url = os.getenv("DATABASE_URL")
        if not url:
            raise RuntimeError("DATABASE_URL is not set. Add it to backend/.env")
        _pool = ThreadedConnectionPool(
            1, 10, url,
            keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=5,
        )
    return _pool


@contextmanager
def get_conn():
    pool = _get_pool()
    conn = pool.getconn()
    broken = bool(conn.closed)
    try:
        yield conn
        conn.commit()
    except _DEAD:
        broken = True          # dead connection: throw it away instead of reusing it
        raise
    except Exception:
        try:
            conn.rollback()
        except Exception:
            broken = True
        raise
    finally:
        pool.putconn(conn, close=broken or bool(conn.closed))


@contextmanager
def transaction():
    if _transaction.get() is not None:
        raise RuntimeError("A database transaction is already active.")
    with get_conn() as conn:
        token = _transaction.set(conn)
        try:
            yield
        finally:
            _transaction.reset(token)


def _run(conn, sql, params, one):
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, params or ())
        if cur.description is None:
            return None
        return cur.fetchone() if one else cur.fetchall()


def query(sql, params=None, one=False):
    """Run SQL. Returns list of dicts (or one dict / None when one=True).
    For INSERT/UPDATE/DELETE without RETURNING, returns None.
    If a pooled connection turns out to be dead, it is discarded and the query is retried."""
    if (conn := _transaction.get()) is not None:
        return _run(conn, sql, params, one)
    for attempt in range(3):
        try:
            with get_conn() as conn:
                return _run(conn, sql, params, one)
        except _DEAD:
            if attempt == 2:
                raise