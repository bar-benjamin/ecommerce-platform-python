"""The checkout state machine. Read this file to see the whole flow.

    PENDING ──> AWAITING_PAYMENT ──> PAID ──> CANCELLING ──> CANCELLED
       └──────> REJECTED

Each step runs in one transaction: check the current status, change it, and save the next
command or event in the outbox. A message that doesn't fit the current status is ignored, so a
late or repeated message can't move an order backwards.
"""

import logging
from uuid import UUID

from ordering.repository import OrderRecord, OrderRepository
from ordering.schemas import Order, OrderStatus
from shop_common.errors import Conflict, NotFound
from shop_common.messaging.contracts import (
    ChargePayment,
    DeductStock,
    OrderCancelled,
    OrderPaid,
    OrderRejected,
    PricedStockLine,
    RefundPayment,
    RestoreStock,
    StockLine,
)
from shop_common.messaging.outbox import PostgresOutbox
from shop_common.postgres import Connection

logger = logging.getLogger(__name__)


class CheckoutSaga:
    """Every method must run inside the caller's transaction."""

    def __init__(self, connection: Connection) -> None:
        self._orders = OrderRepository(connection)
        self._outbox = PostgresOutbox(connection)

    async def start(self, order: Order) -> None:
        lines = [
            PricedStockLine(
                product_id=line.product_id,
                quantity=line.quantity,
                unit_price_cents=line.unit_price_cents,
            )
            for line in order.lines
        ]
        await self._outbox.add(DeductStock(order_id=order.id, lines=lines))

    async def stock_deducted(self, order_id: UUID) -> None:
        if record := await self._lock_expecting(order_id, OrderStatus.PENDING):
            await self._orders.set_status(order_id, OrderStatus.AWAITING_PAYMENT)
            await self._outbox.add(
                ChargePayment(
                    order_id=order_id,
                    user_id=record.user_id,
                    amount_cents=record.order.total_cents,
                    currency=record.order.currency,
                )
            )

    async def stock_rejected(self, order_id: UUID, reason: str) -> None:
        if record := await self._lock_expecting(order_id, OrderStatus.PENDING):
            await self._orders.set_status(order_id, OrderStatus.REJECTED, reason)
            await self._outbox.add(OrderRejected(**_event_fields(record), reason=reason))

    async def payment_succeeded(self, order_id: UUID) -> None:
        if record := await self._lock_expecting(order_id, OrderStatus.AWAITING_PAYMENT):
            await self._orders.set_status(order_id, OrderStatus.PAID)
            await self._outbox.add(OrderPaid(**_event_fields(record)))

    async def cancel(self, user_id: UUID, order_id: UUID) -> None:
        record = await self._orders.lock(order_id)
        if record is None or record.user_id != user_id:
            raise NotFound("No order has this id")
        status = record.order.status
        if status in (OrderStatus.CANCELLING, OrderStatus.CANCELLED):
            return
        if status is not OrderStatus.PAID:
            raise Conflict(f"Only a paid order can be cancelled, this one is {status}")
        await self._orders.set_status(order_id, OrderStatus.CANCELLING)
        await self._outbox.add(RefundPayment(order_id=order_id))

    async def payment_refunded(self, order_id: UUID) -> None:
        if record := await self._lock_expecting(order_id, OrderStatus.CANCELLING):
            await self._orders.set_status(order_id, OrderStatus.CANCELLED)
            # Putting stock back can't be refused, so the saga doesn't wait for an answer.
            lines = [
                StockLine(product_id=line.product_id, quantity=line.quantity)
                for line in record.order.lines
            ]
            await self._outbox.add(RestoreStock(order_id=order_id, lines=lines))
            await self._outbox.add(OrderCancelled(**_event_fields(record)))

    async def _lock_expecting(self, order_id: UUID, expected: OrderStatus) -> OrderRecord | None:
        record = await self._orders.lock(order_id)
        if record is None:
            raise LookupError(f"Order {order_id} does not exist")
        if record.order.status is not expected:
            logger.warning(
                "Ignored a message for order %s: expected %s, found %s",
                order_id,
                expected,
                record.order.status,
            )
            return None
        return record


def _event_fields(record: OrderRecord) -> dict[str, object]:
    return {
        "order_id": record.order.id,
        "user_id": record.user_id,
        "email": record.email,
        "total_cents": record.order.total_cents,
        "currency": record.order.currency,
    }
