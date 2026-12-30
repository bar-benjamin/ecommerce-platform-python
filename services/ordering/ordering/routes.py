from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, status

from ordering.schemas import Cart, Order, OrderPage, SetCartItemRequest
from ordering.service import CartService, OrderService
from shop_common.auth import CurrentUser

cart_router = APIRouter(prefix="/api/v1/cart", tags=["cart"])
order_router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


def _carts(request: Request) -> CartService:
    service: CartService = request.app.state.carts
    return service


def _orders(request: Request) -> OrderService:
    service: OrderService = request.app.state.orders
    return service


Carts = Annotated[CartService, Depends(_carts)]
Orders = Annotated[OrderService, Depends(_orders)]
# The id goes into a URL we call, so only the exact shape of a product id gets through.
ProductId = Annotated[str, Path(pattern=r"^[0-9a-f]{24}$")]


@cart_router.get("")
async def get_cart(user: CurrentUser, carts: Carts) -> Cart:
    return await carts.get(user.id)


@cart_router.put("/items/{product_id}")
async def set_cart_item(
    product_id: ProductId, body: SetCartItemRequest, user: CurrentUser, carts: Carts
) -> Cart:
    """Sets the quantity instead of adding to it, so repeating the request is harmless."""
    return await carts.set_item(user.id, product_id, body.quantity)


@cart_router.delete("/items/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_cart_item(product_id: ProductId, user: CurrentUser, carts: Carts) -> None:
    await carts.remove_item(user.id, product_id)


@order_router.post("", status_code=status.HTTP_202_ACCEPTED)
async def check_out(
    user: CurrentUser, orders: Orders, idempotency_key: Annotated[UUID, Header()]
) -> Order:
    """Accepts the order and returns at once. Poll the order to see how it ends."""
    return await orders.check_out(user, idempotency_key)


@order_router.get("")
async def list_orders(
    user: CurrentUser,
    orders: Orders,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: UUID | None = None,
) -> OrderPage:
    return await orders.list_orders(user.id, limit, cursor)


@order_router.get("/{order_id}")
async def get_order(order_id: UUID, user: CurrentUser, orders: Orders) -> Order:
    return await orders.get(user.id, order_id)


@order_router.post("/{order_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
async def cancel_order(order_id: UUID, user: CurrentUser, orders: Orders) -> Order:
    return await orders.cancel(user.id, order_id)
