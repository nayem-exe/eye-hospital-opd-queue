"""MySQL 8.x connection pooling and explicit transaction management."""

from contextlib import contextmanager
import logging
from typing import Any, Iterator

from mysql.connector import Error as MySQLError
from mysql.connector.pooling import MySQLConnectionPool, PooledMySQLConnection

from app.config import get_settings

logger = logging.getLogger(__name__)

_pool: MySQLConnectionPool | None = None


def init_db_pool() -> MySQLConnectionPool:
    """Initialize and cache the MySQLConnectionPool singleton."""
    global _pool
    if _pool is None:
        settings = get_settings()
        _pool = MySQLConnectionPool(
            pool_name=settings.db_pool_name,
            pool_size=settings.db_pool_size,
            pool_reset_session=True,
            host=settings.db_host,
            port=settings.db_port,
            user=settings.db_user,
            password=settings.db_password,
            database=settings.db_name,
            autocommit=False,
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
        )
        logger.info(
            "Initialized MySQL connection pool '%s' (size=%d, db=%s)",
            settings.db_pool_name,
            settings.db_pool_size,
            settings.db_name,
        )
    return _pool


def close_db_pool() -> None:
    """Reset the pool reference on application shutdown."""
    global _pool
    _pool = None


def get_connection() -> PooledMySQLConnection:
    """Acquire a pooled MySQL connection."""
    pool = init_db_pool()
    return pool.get_connection()


@contextmanager
def db_cursor(*, dictionary: bool = True, transactional: bool = False) -> Iterator[Any]:
    """Yield a MySQL cursor with explicit transaction boundaries.

    When transactional=True, issues START TRANSACTION before yielding,
    COMMIT on clean exit, and ROLLBACK on any exception.
    """
    conn = get_connection()
    cursor = conn.cursor(dictionary=dictionary)
    try:
        if transactional:
            conn.start_transaction()
        yield cursor
        if transactional:
            conn.commit()
    except Exception:
        if transactional:
            try:
                conn.rollback()
            except MySQLError:
                logger.exception("Failed to rollback MySQL transaction")
        raise
    finally:
        cursor.close()
        conn.close()


def check_db_health() -> bool:
    """Verify database connectivity with a lightweight SELECT 1 query."""
    try:
        with db_cursor(dictionary=False, transactional=False) as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
            return bool(row and row[0] == 1)
    except MySQLError:
        logger.exception("Database healthcheck failed")
        return False
