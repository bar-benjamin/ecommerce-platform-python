from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel


class PaymentStatus(StrEnum):
    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    REFUNDED = "REFUNDED"


class Payment(BaseModel):
    id: UUID
    order_id: UUID
    status: PaymentStatus
    amount_cents: int
    currency: str
    provider_reference: str | None
    created_at: datetime
