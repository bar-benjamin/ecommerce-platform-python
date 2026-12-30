from uuid import UUID

from notifications.email import EmailSender
from notifications.repository import NotificationRepository
from notifications.schemas import Notification
from shop_common.messaging.broker import Handlers
from shop_common.messaging.contracts import OrderCancelled, OrderEvent, OrderPaid, OrderRejected
from shop_common.postgres import Pool


class NotificationService:
    def __init__(self, pool: Pool, sender: EmailSender) -> None:
        self._pool = pool
        self._sender = sender

    def handlers(self) -> Handlers:
        return (
            Handlers()
            .on(OrderPaid, self._order_paid)
            .on(OrderRejected, self._order_rejected)
            .on(OrderCancelled, self._order_cancelled)
        )

    async def list_for_user(self, user_id: UUID, limit: int) -> list[Notification]:
        async with self._pool.acquire() as connection:
            return await NotificationRepository(connection).list_for_user(user_id, limit)

    async def _order_paid(self, message_id: UUID, event: OrderPaid) -> None:
        body = f"We received {_money(event)} for order {event.order_id}. Thank you."
        await self._notify(message_id, event, "Your order is confirmed", body)

    async def _order_rejected(self, message_id: UUID, event: OrderRejected) -> None:
        body = f"Order {event.order_id} did not go through. {event.reason}. You were not charged."
        await self._notify(message_id, event, "We could not complete your order", body)

    async def _order_cancelled(self, message_id: UUID, event: OrderCancelled) -> None:
        body = f"Order {event.order_id} is cancelled and {_money(event)} is on its way back."
        await self._notify(message_id, event, "Your order is cancelled", body)

    async def _notify(self, message_id: UUID, event: OrderEvent, subject: str, body: str) -> None:
        """A sent email can't be rolled back, so this can't be exactly once.

        We send first and record it second. A crash in between sends the email twice, which beats
        never sending it.
        """
        async with self._pool.acquire() as connection:
            notification = await NotificationRepository(connection).get_or_create(
                message_id, event, subject, body
            )
        if notification.sent_at is not None:
            return
        await self._sender.send(event.email, subject, body)
        async with self._pool.acquire() as connection:
            await NotificationRepository(connection).mark_sent(notification.id)


def _money(event: OrderEvent) -> str:
    return f"{event.total_cents // 100}.{event.total_cents % 100:02d} {event.currency}"
