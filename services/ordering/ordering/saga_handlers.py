"""Feeds replies from catalog and payments into the saga, once each."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from ordering.saga import CheckoutSaga
from shop_common.messaging.broker import Handlers
from shop_common.messaging.contracts import (
    PaymentRefunded,
    PaymentSucceeded,
    StockDeducted,
    StockRejected,
)
from shop_common.messaging.outbox import PostgresInbox
from shop_common.postgres import Pool

logger = logging.getLogger(__name__)


class SagaHandlers:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def handlers(self) -> Handlers:
        return (
            Handlers()
            .on(StockDeducted, self._stock_deducted)
            .on(StockRejected, self._stock_rejected)
            .on(PaymentSucceeded, self._payment_succeeded)
            .on(PaymentRefunded, self._payment_refunded)
        )

    @asynccontextmanager
    async def _saga(self, message_id: UUID) -> AsyncIterator[CheckoutSaga | None]:
        """Opens the transaction. Yields None when this message was handled before."""
        async with self._pool.acquire() as connection, connection.transaction():
            if await PostgresInbox(connection).is_new(message_id):
                yield CheckoutSaga(connection)
            else:
                logger.info("Skipped duplicate message %s", message_id)
                yield None

    async def _stock_deducted(self, message_id: UUID, event: StockDeducted) -> None:
        async with self._saga(message_id) as saga:
            if saga:
                await saga.stock_deducted(event.order_id)

    async def _stock_rejected(self, message_id: UUID, event: StockRejected) -> None:
        async with self._saga(message_id) as saga:
            if saga:
                await saga.stock_rejected(event.order_id, event.reason)

    async def _payment_succeeded(self, message_id: UUID, event: PaymentSucceeded) -> None:
        async with self._saga(message_id) as saga:
            if saga:
                await saga.payment_succeeded(event.order_id)

    async def _payment_refunded(self, message_id: UUID, event: PaymentRefunded) -> None:
        async with self._saga(message_id) as saga:
            if saga:
                await saga.payment_refunded(event.order_id)
