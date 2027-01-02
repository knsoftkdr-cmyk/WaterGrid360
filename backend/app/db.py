"""Database connection pool (psycopg 3) for Supabase Postgres."""

import threading
from collections.abc import Iterator

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import get_settings

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


class DatabaseNotConfigured(RuntimeError):
    pass


def get_pool() -> ConnectionPool:
    # one pool per process: without the lock, requests arriving together each open their own
    if _pool is None:
        with _pool_lock:
            return _open_pool()
    return _pool


def _open_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        settings = get_settings()
        if not settings.database_configured:
            raise DatabaseNotConfigured("DATABASE_URL is not set. Add it to the project .env file.")
        _pool = ConnectionPool(
            settings.database_url,
            min_size=1,
            max_size=max(2, settings.db_pool_max),
            kwargs={"row_factory": dict_row, "prepare_threshold": None, "keepalives": 1, "keepalives_idle": 30},  # safe with Supabase pooler
            check=ConnectionPool.check_connection, # safe with Supabase pooler
            reset=reset_session,
            open=True,
        )
    return _pool


def reset_session(conn) -> None:
    """Undo a request's tenant scope (see api.deps.tenant_conn) before the connection serves anyone else."""
    conn.execute("reset role")
    conn.execute("select set_config('wg.tenant_id', '', false)")
    conn.commit()


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_conn() -> Iterator:
    """FastAPI dependency: one pooled connection per request."""
    with get_pool().connection() as conn:
        yield conn
