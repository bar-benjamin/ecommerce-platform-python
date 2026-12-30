from uuid import UUID

import asyncpg

from payments.schemas import Payment, PaymentStatus
from shop_common.postgres import Connection


class PaymentRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def get_or_create(
        self, order_id: UUID, user_id: UUID, amount_cents: int, currency: str
    ) -> Payment:
        """The unique order_id means an order can never have two payments."""
        await self._connection.execute(
            """
            INSERT INTO payments (order_id, user_id, status, amount_cents, currency)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (order_id) DO NOTHING
            """,
            order_id,
            user_id,
            PaymentStatus.PENDING.value,
            amount_cents,
            currency,
        )
        payment = await self.find_by_order(order_id)
        assert payment is not None
        return payment

    async def find_by_order(self, order_id: UUID) -> Payment | None:
        row = await self._connection.fetchrow(
            "SELECT * FROM payments WHERE order_id = $1", order_id
        )
        return _to_payment(row)

    async def find_for_user(self, order_id: UUID, user_id: UUID) -> Payment | None:
        row = await self._connection.fetchrow(
            "SELECT * FROM payments WHERE order_id = $1 AND user_id = $2", order_id, user_id
        )
        return _to_payment(row)

    async def mark_succeeded(self, payment_id: UUID, provider_reference: str) -> None:
        await self._connection.execute(
            """
            UPDATE payments SET status = $2, provider_reference = $3, updated_at = now()
            WHERE id = $1 AND status = $4
            """,
            payment_id,
            PaymentStatus.SUCCEEDED.value,
            provider_reference,
            PaymentStatus.PENDING.value,
        )

    async def mark_refunded(self, payment_id: UUID) -> None:
        await self._connection.execute(
            "UPDATE payments SET status = $2, updated_at = now() WHERE id = $1",
            payment_id,
            PaymentStatus.REFUNDED.value,
        )


def _to_payment(row: asyncpg.Record | None) -> Payment | None:
    return Payment.model_validate(dict(row)) if row else None
