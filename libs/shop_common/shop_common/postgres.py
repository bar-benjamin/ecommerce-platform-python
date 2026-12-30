import asyncpg
from asyncpg.pool import PoolConnectionProxy

type Connection = asyncpg.Connection[asyncpg.Record] | PoolConnectionProxy[asyncpg.Record]
type Pool = asyncpg.Pool[asyncpg.Record]


def create_pool(url: str, max_size: int) -> Pool:
    """Returns a pool that opens when it is entered with ``async with``."""
    return asyncpg.create_pool(url, min_size=1, max_size=max_size, command_timeout=10, timeout=5)
