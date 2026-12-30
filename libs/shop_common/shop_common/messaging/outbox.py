"""Transactional outbox and inbox.

A service saves its messages in the same transaction as its data, so it can't store one and
lose the other. A relay publishes them afterwards. It can publish the same message twice, which
is why every consumer records the ids it has handled.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Protocol
from uuid import UUID, uuid4

import asyncpg

from shop_common.messaging.broker import OutgoingMessage
from shop_common.messaging.contracts import Message
from shop_common.observability import correlation_id
from shop_common.postgres import Connection, Pool

logger = logging.getLogger(__name__)

type Publish = Callable[[OutgoingMessage], Awaitable[None]]

_BATCH_SIZE = 50
_IDLE_SECONDS = 0.2
_MAX_BACKOFF_SECONDS = 10.0
_RETENTION = "7 days"


def to_outgoing(message: Message) -> OutgoingMessage:
    return OutgoingMessage(uuid4(), message.type, message.model_dump_json(), correlation_id.get())


class OutboxStore(Protocol):
    async def publish_batch(self, publish: Publish) -> int:
        """Publishes waiting messages and returns how many it sent."""


class PostgresOutbox:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def add(self, message: Message) -> None:
        """Must run in the transaction that changes the data the message is about."""
        assert self._connection.is_in_transaction(), "outbox.add needs an open transaction"
        outgoing = to_outgoing(message)
        await self._connection.execute(
            "INSERT INTO outbox (id, type, body, correlation_id) VALUES ($1, $2, $3, $4)",
            outgoing.id,
            outgoing.type,
            outgoing.body,
            outgoing.correlation_id,
        )


class PostgresInbox:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def is_new(self, message_id: UUID) -> bool:
        """Records the id. False means another delivery already did this work."""
        assert self._connection.is_in_transaction(), "inbox.is_new needs an open transaction"
        inserted = await self._connection.fetchval(
            "INSERT INTO inbox (message_id) VALUES ($1) ON CONFLICT DO NOTHING RETURNING true",
            message_id,
        )
        return inserted is True


class PostgresOutboxStore:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def publish_batch(self, publish: Publish) -> int:
        """SKIP LOCKED lets several relays run at once without sending the same rows."""
        async with self._pool.acquire() as connection, connection.transaction():
            rows = await connection.fetch(
                """
                SELECT id, type, body, correlation_id
                FROM outbox
                WHERE published_at IS NULL
                ORDER BY created_at
                LIMIT $1
                FOR UPDATE SKIP LOCKED
                """,
                _BATCH_SIZE,
            )
            published, failure = await _publish_until_failure(rows, publish)
            await connection.execute(
                "UPDATE outbox SET published_at = now() WHERE id = ANY($1::uuid[])",
                published,
            )
        # Raised after the commit, so messages that did go out are not sent again.
        if failure is not None:
            raise failure
        return len(published)

    async def delete_old(self) -> None:
        async with self._pool.acquire() as connection:
            await connection.execute(
                "DELETE FROM outbox WHERE published_at < now() - $1::text::interval", _RETENTION
            )
            await connection.execute(
                "DELETE FROM inbox WHERE processed_at < now() - $1::text::interval", _RETENTION
            )


async def _publish_until_failure(
    rows: list[asyncpg.Record], publish: Publish
) -> tuple[list[UUID], Exception | None]:
    published: list[UUID] = []
    for row in rows:
        try:
            await publish(OutgoingMessage(**dict(row)))
        except Exception as error:
            return published, error
        published.append(row["id"])
    return published, None


async def _relay(store: OutboxStore, publish: Publish) -> None:
    backoff = _IDLE_SECONDS
    while True:
        try:
            sent = await store.publish_batch(publish)
            backoff = _IDLE_SECONDS
            if sent == 0:
                await asyncio.sleep(_IDLE_SECONDS)
        except Exception:
            logger.exception("Outbox relay failed, retrying in %.1f seconds", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, _MAX_BACKOFF_SECONDS)


async def _clean_up(store: PostgresOutboxStore) -> None:
    while True:
        try:
            await store.delete_old()
        except Exception:
            logger.exception("Could not delete old outbox and inbox rows")
        await asyncio.sleep(3600)


@contextlib.asynccontextmanager
async def outbox_relay(store: OutboxStore, publish: Publish) -> AsyncIterator[None]:
    """Publishes waiting messages in the background until the block ends."""
    tasks = [asyncio.create_task(_relay(store, publish), name="outbox-relay")]
    if isinstance(store, PostgresOutboxStore):
        tasks.append(asyncio.create_task(_clean_up(store), name="outbox-clean-up"))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
