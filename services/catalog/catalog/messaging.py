"""The outbox and inbox from shop_common, stored in MongoDB."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from pymongo import ASCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from catalog.database import Database
from shop_common.messaging.broker import OutgoingMessage
from shop_common.messaging.contracts import Message
from shop_common.messaging.outbox import Publish, to_outgoing

_LEASE = timedelta(seconds=30)
_BATCH_SIZE = 50


class MongoOutbox:
    def __init__(self, database: Database, session: AsyncClientSession) -> None:
        self._outbox = database.outbox
        self._session = session

    async def add(self, message: Message) -> None:
        """Must run in the transaction that changes the data the message is about."""
        assert self._session.in_transaction, "outbox.add needs an open transaction"
        outgoing = to_outgoing(message)
        now = datetime.now(UTC)
        await self._outbox.insert_one(
            {
                "_id": outgoing.id,
                "type": outgoing.type,
                "body": outgoing.body,
                "correlation_id": outgoing.correlation_id,
                "created_at": now,
                "claimable_at": now,
                "published": False,
            },
            session=self._session,
        )


class MongoInbox:
    def __init__(self, database: Database, session: AsyncClientSession) -> None:
        self._inbox = database.inbox
        self._session = session

    async def record(self, message_id: UUID) -> None:
        """Raises DuplicateKeyError when another delivery already did this work."""
        assert self._session.in_transaction, "inbox.record needs an open transaction"
        await self._inbox.insert_one(
            {"_id": message_id, "processed_at": datetime.now(UTC)}, session=self._session
        )


class MongoOutboxStore:
    """MongoDB has no SKIP LOCKED, so a relay leases one message at a time.

    If the relay dies, the lease runs out and another relay sends the message.
    """

    def __init__(self, database: Database) -> None:
        self._outbox = database.outbox

    async def publish_batch(self, publish: Publish) -> int:
        sent = 0
        while sent < _BATCH_SIZE and (message := await self._claim()) is not None:
            try:
                await publish(message)
            except Exception:
                await self._release(message.id)
                raise
            await self._outbox.update_one(
                {"_id": message.id},
                {"$set": {"published": True, "published_at": datetime.now(UTC)}},
            )
            sent += 1
        return sent

    async def _claim(self) -> OutgoingMessage | None:
        now = datetime.now(UTC)
        document = await self._outbox.find_one_and_update(
            {"published": False, "claimable_at": {"$lte": now}},
            {"$set": {"claimable_at": now + _LEASE}},
            sort=[("created_at", ASCENDING)],
            return_document=ReturnDocument.AFTER,
        )
        if document is None:
            return None
        return OutgoingMessage(
            document["_id"], document["type"], document["body"], document["correlation_id"]
        )

    async def _release(self, message_id: UUID) -> None:
        await self._outbox.update_one(
            {"_id": message_id}, {"$set": {"claimable_at": datetime.now(UTC)}}
        )
