from uuid import UUID

from ordering.catalog_client import CatalogClient
from ordering.repository import CartRepository, OrderRepository
from ordering.saga import CheckoutSaga
from ordering.schemas import Cart, Order, OrderPage
from shop_common.auth import User
from shop_common.errors import Conflict, NotFound
from shop_common.postgres import Pool


class CartService:
    def __init__(self, pool: Pool, catalog: CatalogClient) -> None:
        self._pool = pool
        self._catalog = catalog

    async def get(self, user_id: UUID) -> Cart:
        async with self._pool.acquire() as connection:
            return Cart(items=await CartRepository(connection).items(user_id))

    async def set_item(self, user_id: UUID, product_id: str, quantity: int) -> Cart:
        # The HTTP call happens before we borrow a connection, so a slow catalog can't hold it.
        product = await self._catalog.get_product(product_id)
        async with self._pool.acquire() as connection:
            carts = CartRepository(connection)
            await carts.set_item(user_id, product, quantity)
            return Cart(items=await carts.items(user_id))

    async def remove_item(self, user_id: UUID, product_id: str) -> None:
        async with self._pool.acquire() as connection:
            await CartRepository(connection).remove_item(user_id, product_id)


class OrderService:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def check_out(self, user: User, idempotency_key: UUID) -> Order:
        """Turns the cart into an order. The same key always returns the same order."""
        async with self._pool.acquire() as connection, connection.transaction():
            orders = OrderRepository(connection)
            await orders.lock_checkout(user.id)
            if existing := await orders.find_by_idempotency_key(user.id, idempotency_key):
                return existing
            lines = await CartRepository(connection).take_items(user.id)
            if not lines:
                raise Conflict("The cart is empty")
            order = await orders.add(user, idempotency_key, lines)
            await CheckoutSaga(connection).start(order)
            return order

    async def get(self, user_id: UUID, order_id: UUID) -> Order:
        async with self._pool.acquire() as connection:
            order = await OrderRepository(connection).find(order_id, user_id)
        if order is None:
            raise NotFound("No order has this id")
        return order

    async def list_orders(self, user_id: UUID, limit: int, before: UUID | None) -> OrderPage:
        async with self._pool.acquire() as connection:
            found = await OrderRepository(connection).list_for_user(user_id, limit + 1, before)
        items = found[:limit]
        return OrderPage(items=items, next_cursor=items[-1].id if len(found) > limit else None)

    async def cancel(self, user_id: UUID, order_id: UUID) -> Order:
        async with self._pool.acquire() as connection, connection.transaction():
            await CheckoutSaga(connection).cancel(user_id, order_id)
        return await self.get(user_id, order_id)
