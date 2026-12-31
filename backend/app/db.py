from collections.abc import Iterator

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import get_settings

_pools: dict[str, ConnectionPool] = {}


def _pool(name: str, url: str) -> ConnectionPool:
    pool = _pools.get(name)
    if pool is None:
        settings = get_settings()
        pool = ConnectionPool(
            url,
            min_size=settings.db_pool_min,
            max_size=settings.db_pool_max,
            kwargs={"row_factory": dict_row, "autocommit": False},
            check=ConnectionPool.check_connection,        # a hosted database that slept has closed them
            open=True,
            name=f"pharma-{name}",
        )
        _pools[name] = pool
    return pool


def main_pool() -> ConnectionPool:
    return _pool("main", get_settings().database_url)


def staff_pool() -> ConnectionPool:
    settings = get_settings()
    if not settings.staff_database_url:
        return main_pool()
    return _pool("staff", settings.staff_database_url)


def get_db() -> Iterator[Connection]:
    """One connection and transaction per request; committed when the handler succeeds, before the reply is sent
    (`scope="function"` where it is used), so that the next request always sees what this one saved."""
    with main_pool().connection() as conn:
        yield conn


def get_staff_db() -> Iterator[Connection]:
    with staff_pool().connection() as conn:
        yield conn


def close_pools() -> None:
    for pool in _pools.values():
        pool.close()
    _pools.clear()
