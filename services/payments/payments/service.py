"""Charges and refunds, with the provider call kept outside our database transactions.

Holding a transaction open during a network call would block connections and locks for as long
as the provider takes. The price is a gap: we can crash after the provider took the money and
before we saved it. The message is then redelivered, and the idempotency key makes the second
call return the first result.
"""

import logging
from uuid import UUID

from payments.provider import PaymentProvider
from payments.repository import PaymentRepository
from payments.schemas import Payment
from shop_common.errors import NotFound
from shop_common.messaging.broker import Handlers
from shop_common.messaging.contracts import (
    ChargePayment,
    PaymentRefunded,
    PaymentSucceeded,
    RefundPayment,
)
from shop_common.messaging.outbox import PostgresInbox, PostgresOutbox
from shop_common.postgres import Pool

logger = logging.getLogger(__name__)


class PaymentService:
    def __init__(self, pool: Pool, provider: PaymentProvider) -> None:
        self._pool = pool
        self._provider = provider

    def handlers(self) -> Handlers:
        return Handlers().on(ChargePayment, self.charge).on(RefundPayment, self.refund)

    async def get(self, user_id: UUID, order_id: UUID) -> Payment:
        async with self._pool.acquire() as connection:
            payment = await PaymentRepository(connection).find_for_user(order_id, user_id)
        if payment is None:
            raise NotFound("No payment exists for this order")
        return payment

    async def charge(self, message_id: UUID, command: ChargePayment) -> None:
        async with self._pool.acquire() as connection:
            payment = await PaymentRepository(connection).get_or_create(
                command.order_id, command.user_id, command.amount_cents, command.currency
            )

        reference = await self._provider.charge(
            f"charge_{payment.id}", payment.amount_cents, payment.currency
        )

        async with self._pool.acquire() as connection, connection.transaction():
            if not await PostgresInbox(connection).is_new(message_id):
                logger.info("Skipped duplicate message %s", message_id)
                return
            await PaymentRepository(connection).mark_succeeded(payment.id, reference)
            await PostgresOutbox(connection).add(PaymentSucceeded(order_id=command.order_id))

    async def refund(self, message_id: UUID, command: RefundPayment) -> None:
        async with self._pool.acquire() as connection:
            payment = await PaymentRepository(connection).find_by_order(command.order_id)
        if payment is None or payment.provider_reference is None:
            raise LookupError(f"Order {command.order_id} has no completed payment to refund")

        await self._provider.refund(f"refund_{payment.id}", payment.provider_reference)

        async with self._pool.acquire() as connection, connection.transaction():
            if not await PostgresInbox(connection).is_new(message_id):
                logger.info("Skipped duplicate message %s", message_id)
                return
            await PaymentRepository(connection).mark_refunded(payment.id)
            await PostgresOutbox(connection).add(PaymentRefunded(order_id=command.order_id))
