"""Catalog's part of the checkout saga: take stock for an order, or put it back."""

import logging
from uuid import UUID

from pymongo.asynchronous.client_session import AsyncClientSession
from pymongo.errors import DuplicateKeyError

from catalog.database import Database, MongoClient
from catalog.messaging import MongoInbox, MongoOutbox
from catalog.repository import ProductRepository
from shop_common.messaging.broker import Handlers
from shop_common.messaging.contracts import (
    DeductStock,
    RestoreStock,
    StockDeducted,
    StockRejected,
)

logger = logging.getLogger(__name__)


class _LineUnavailable(Exception):
    """Rolls the transaction back, so an order gets all of its lines or none."""


class StockHandlers:
    def __init__(self, client: MongoClient, database: Database) -> None:
        self._client = client
        self._database = database

    def handlers(self) -> Handlers:
        return Handlers().on(DeductStock, self.deduct).on(RestoreStock, self.restore)

    async def deduct(self, message_id: UUID, command: DeductStock) -> None:
        async def deduct_all(session: AsyncClientSession) -> None:
            await MongoInbox(self._database, session).record(message_id)
            products = ProductRepository(self._database, session)
            # The same order every time, so two orders can't each hold what the other needs.
            for line in sorted(command.lines, key=lambda line: line.product_id):
                stock = await products.adjust_stock(
                    line.product_id, -line.quantity, expected_price_cents=line.unit_price_cents
                )
                if stock is None:
                    raise _LineUnavailable(
                        f"Product {line.product_id} is sold out or its price has changed"
                    )
            await MongoOutbox(self._database, session).add(StockDeducted(order_id=command.order_id))

        async def reject(session: AsyncClientSession, reason: str) -> None:
            await MongoInbox(self._database, session).record(message_id)
            await MongoOutbox(self._database, session).add(
                StockRejected(order_id=command.order_id, reason=reason)
            )

        async with self._client.start_session() as session:
            try:
                await session.with_transaction(deduct_all)
            except DuplicateKeyError:
                logger.info("Skipped duplicate message %s", message_id)
            except _LineUnavailable as error:
                reason = str(error)
                await session.with_transaction(lambda session: reject(session, reason))

    async def restore(self, message_id: UUID, command: RestoreStock) -> None:
        async def restore_all(session: AsyncClientSession) -> None:
            await MongoInbox(self._database, session).record(message_id)
            products = ProductRepository(self._database, session)
            for line in sorted(command.lines, key=lambda line: line.product_id):
                if await products.adjust_stock(line.product_id, line.quantity) is None:
                    logger.warning("Product %s was deleted, nothing to restore", line.product_id)

        async with self._client.start_session() as session:
            try:
                await session.with_transaction(restore_all)
            except DuplicateKeyError:
                logger.info("Skipped duplicate message %s", message_id)
