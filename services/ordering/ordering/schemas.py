from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field, computed_field

MAX_QUANTITY = 1000


class Line(BaseModel):
    """A product with the name and price the shopper saw when adding it."""

    product_id: str
    name: str
    unit_price_cents: int
    currency: str
    quantity: int

    @computed_field  # type: ignore[prop-decorator]
    @property
    def subtotal_cents(self) -> int:
        return self.unit_price_cents * self.quantity


class SetCartItemRequest(BaseModel):
    quantity: int = Field(ge=1, le=MAX_QUANTITY)


class Cart(BaseModel):
    items: list[Line]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_cents(self) -> int:
        return sum(item.subtotal_cents for item in self.items)


class OrderStatus(StrEnum):
    PENDING = "PENDING"
    AWAITING_PAYMENT = "AWAITING_PAYMENT"
    PAID = "PAID"
    REJECTED = "REJECTED"
    CANCELLING = "CANCELLING"
    CANCELLED = "CANCELLED"


class Order(BaseModel):
    id: UUID
    status: OrderStatus
    status_reason: str | None
    total_cents: int
    currency: str
    lines: list[Line]
    created_at: datetime


class OrderPage(BaseModel):
    items: list[Order]
    next_cursor: UUID | None
