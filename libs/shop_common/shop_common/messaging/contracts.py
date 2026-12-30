"""Every message that crosses a service boundary.

Commands ask one service to act. Events say what already happened. The type doubles as the
RabbitMQ routing key. Only add optional fields: old messages may still be waiting in a queue.
"""

from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: ClassVar[str]


class StockLine(BaseModel):
    model_config = ConfigDict(frozen=True)

    product_id: str
    quantity: int = Field(gt=0)


class PricedStockLine(StockLine):
    unit_price_cents: int = Field(ge=0)


# Commands


class DeductStock(Message):
    type = "catalog.deduct_stock"

    order_id: UUID
    lines: list[PricedStockLine]


class RestoreStock(Message):
    type = "catalog.restore_stock"

    order_id: UUID
    lines: list[StockLine]


class ChargePayment(Message):
    type = "payments.charge"

    order_id: UUID
    user_id: UUID
    amount_cents: int = Field(ge=0)
    currency: str


class RefundPayment(Message):
    type = "payments.refund"

    order_id: UUID


# Events


class StockDeducted(Message):
    type = "stock.deducted"

    order_id: UUID


class StockRejected(Message):
    type = "stock.rejected"

    order_id: UUID
    reason: str


class PaymentSucceeded(Message):
    type = "payment.succeeded"

    order_id: UUID


class PaymentRefunded(Message):
    type = "payment.refunded"

    order_id: UUID


class OrderEvent(Message):
    order_id: UUID
    user_id: UUID
    email: str
    total_cents: int
    currency: str


class OrderPaid(OrderEvent):
    type = "order.paid"


class OrderRejected(OrderEvent):
    type = "order.rejected"

    reason: str


class OrderCancelled(OrderEvent):
    type = "order.cancelled"
