from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class Notification(BaseModel):
    id: UUID
    order_id: UUID
    subject: str
    body: str
    created_at: datetime
    sent_at: datetime | None
