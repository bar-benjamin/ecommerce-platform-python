from dataclasses import dataclass
from uuid import UUID

import asyncpg

from ordering.catalog_client import CatalogProduct
from ordering.schemas import Line, Order, OrderStatus
from shop_common.auth import User
from shop_common.postgres import Connection

_LINE_COLUMNS = "product_id, name, unit_price_cents, currency, quantity"


class CartRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def items(self, user_id: UUID) -> list[Line]:
        rows = await self._connection.fetch(
            f"SELECT {_LINE_COLUMNS} FROM cart_items WHERE user_id = $1 ORDER BY added_at",  # noqa: S608
            user_id,
        )
        return [_to_line(row) for row in rows]

    async def set_item(self, user_id: UUID, product: CatalogProduct, quantity: int) -> None:
        await self._connection.execute(
            """
            INSERT INTO cart_items (user_id, product_id, name, unit_price_cents, currency, quantity)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (user_id, product_id) DO UPDATE
            SET name = excluded.name,
                unit_price_cents = excluded.unit_price_cents,
                currency = excluded.currency,
                quantity = excluded.quantity
            """,
            user_id,
            product.id,
            product.name,
            product.price_cents,
            product.currency,
            quantity,
        )

    async def remove_item(self, user_id: UUID, product_id: str) -> None:
        await self._connection.execute(
            "DELETE FROM cart_items WHERE user_id = $1 AND product_id = $2", user_id, product_id
        )

    async def take_items(self, user_id: UUID) -> list[Line]:
        """Empties the cart and returns what was in it, in one statement."""
        rows = await self._connection.fetch(
            f"DELETE FROM cart_items WHERE user_id = $1 RETURNING {_LINE_COLUMNS}",  # noqa: S608
            user_id,
        )
        return [_to_line(row) for row in rows]


@dataclass(frozen=True, slots=True)
class OrderRecord:
    """An order plus who placed it. The owner stays out of the public API."""

    order: Order
    user_id: UUID
    email: str


class OrderRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def lock_checkout(self, user_id: UUID) -> None:
        """Makes one shopper's checkouts wait for each other until the transaction ends."""
        await self._connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1::text, 0))", str(user_id)
        )

    async def find_by_idempotency_key(self, user_id: UUID, key: UUID) -> Order | None:
        order_id = await self._connection.fetchval(
            "SELECT id FROM orders WHERE user_id = $1 AND idempotency_key = $2", user_id, key
        )
        return await self.find(order_id, user_id) if order_id else None

    async def add(self, user: User, idempotency_key: UUID, lines: list[Line]) -> Order:
        order_id: UUID = await self._connection.fetchval(
            """
            INSERT INTO orders (user_id, email, idempotency_key, status, total_cents, currency)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id
            """,
            user.id,
            user.email,
            idempotency_key,
            OrderStatus.PENDING.value,
            sum(line.subtotal_cents for line in lines),
            lines[0].currency,
        )
        await self._connection.executemany(
            f"INSERT INTO order_lines (order_id, {_LINE_COLUMNS}) VALUES ($1, $2, $3, $4, $5, $6)",  # noqa: S608
            [
                (
                    order_id,
                    line.product_id,
                    line.name,
                    line.unit_price_cents,
                    line.currency,
                    line.quantity,
                )
                for line in lines
            ],
        )
        order = await self.find(order_id, user.id)
        assert order is not None
        return order

    async def find(self, order_id: UUID, user_id: UUID) -> Order | None:
        """Someone else's order looks exactly like one that doesn't exist."""
        row = await self._connection.fetchrow(
            "SELECT * FROM orders WHERE id = $1 AND user_id = $2", order_id, user_id
        )
        if row is None:
            return None
        lines = await self._lines([order_id])
        return _to_order(row, lines[order_id])

    async def list_for_user(self, user_id: UUID, limit: int, before: UUID | None) -> list[Order]:
        """Newest first. Ids are UUIDv7, so sorting by id is sorting by creation time."""
        rows = await self._connection.fetch(
            """
            SELECT * FROM orders
            WHERE user_id = $1 AND ($2::uuid IS NULL OR id < $2)
            ORDER BY id DESC
            LIMIT $3
            """,
            user_id,
            before,
            limit,
        )
        # One query for every order's lines. Asking once per order would be N+1 queries.
        lines = await self._lines([row["id"] for row in rows])
        return [_to_order(row, lines[row["id"]]) for row in rows]

    async def lock(self, order_id: UUID) -> OrderRecord | None:
        """Loads an order for a status change and blocks other changes until we commit."""
        row = await self._connection.fetchrow(
            "SELECT * FROM orders WHERE id = $1 FOR UPDATE", order_id
        )
        if row is None:
            return None
        lines = await self._lines([order_id])
        return OrderRecord(_to_order(row, lines[order_id]), row["user_id"], row["email"])

    async def set_status(
        self, order_id: UUID, status: OrderStatus, reason: str | None = None
    ) -> None:
        await self._connection.execute(
            "UPDATE orders SET status = $2, status_reason = $3, updated_at = now() WHERE id = $1",
            order_id,
            status.value,
            reason,
        )

    async def _lines(self, order_ids: list[UUID]) -> dict[UUID, list[Line]]:
        rows = await self._connection.fetch(
            f"""
            SELECT order_id, {_LINE_COLUMNS} FROM order_lines
            WHERE order_id = ANY($1::uuid[])
            ORDER BY order_id, product_id
            """,  # noqa: S608
            order_ids,
        )
        lines: dict[UUID, list[Line]] = {order_id: [] for order_id in order_ids}
        for row in rows:
            lines[row["order_id"]].append(_to_line(row))
        return lines


def _to_line(row: asyncpg.Record) -> Line:
    return Line.model_validate(dict(row))


def _to_order(row: asyncpg.Record, lines: list[Line]) -> Order:
    return Order.model_validate({**dict(row), "lines": lines})
