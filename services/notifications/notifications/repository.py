from uuid import UUID

from notifications.schemas import Notification
from shop_common.messaging.contracts import OrderEvent
from shop_common.postgres import Connection


class NotificationRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def get_or_create(
        self, message_id: UUID, event: OrderEvent, subject: str, body: str
    ) -> Notification:
        await self._connection.execute(
            """
            INSERT INTO notifications (message_id, order_id, user_id, recipient, subject, body)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (message_id) DO NOTHING
            """,
            message_id,
            event.order_id,
            event.user_id,
            event.email,
            subject,
            body,
        )
        row = await self._connection.fetchrow(
            "SELECT * FROM notifications WHERE message_id = $1", message_id
        )
        assert row is not None
        return Notification.model_validate(dict(row))

    async def mark_sent(self, notification_id: UUID) -> None:
        await self._connection.execute(
            "UPDATE notifications SET sent_at = now() WHERE id = $1", notification_id
        )

    async def list_for_user(self, user_id: UUID, limit: int) -> list[Notification]:
        rows = await self._connection.fetch(
            "SELECT * FROM notifications WHERE user_id = $1 ORDER BY id DESC LIMIT $2",
            user_id,
            limit,
        )
        return [Notification.model_validate(dict(row)) for row in rows]
