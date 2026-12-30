import asyncio
from uuid import uuid4

from conftest import Client, compose, eventually, run_sql


async def test_paid_order_takes_stock_and_sends_one_email(shopper: Client, new_product) -> None:
    product = await new_product(stock=10, price_cents=2599)
    await shopper.put_in_cart(product, quantity=3)

    order = await shopper.check_out()

    assert order["status"] == "PENDING"
    assert order["total_cents"] == 7797
    await shopper.wait_for_status(order, "PAID")
    assert await shopper.stock(product) == 7
    assert (await shopper.ok("GET", "/cart"))["items"] == []
    assert (await shopper.ok("GET", f"/payments/{order['id']}"))["status"] == "SUCCEEDED"
    emails = await eventually(lambda: shopper.ok("GET", "/notifications"), bool)
    assert [email["subject"] for email in emails] == ["Your order is confirmed"]


async def test_same_key_in_parallel_creates_one_order(shopper: Client, new_product) -> None:
    await shopper.put_in_cart(await new_product())
    key = str(uuid4())

    orders = await asyncio.gather(*(shopper.check_out(key) for _ in range(5)))

    assert len({order["id"] for order in orders}) == 1
    assert len((await shopper.ok("GET", "/orders"))["items"]) == 1


async def test_parallel_buyers_never_oversell(sign_in, new_product) -> None:
    product = await new_product(stock=10)
    buyers = [sign_in() for _ in range(50)]

    async def buy(buyer: Client) -> str:
        await buyer.put_in_cart(product)
        order = await buyer.wait_for_status(await buyer.check_out(), "PAID", "REJECTED", timeout=40)
        status: str = order["status"]
        return status

    results = await asyncio.gather(*(buy(buyer) for buyer in buyers))

    assert results.count("PAID") == 10
    assert results.count("REJECTED") == 40
    assert await buyers[0].stock(product) == 0


async def test_an_order_gets_all_its_lines_or_none(shopper: Client, new_product) -> None:
    plenty, scarce = await new_product(stock=5), await new_product(stock=1)
    await shopper.put_in_cart(plenty, quantity=2)
    await shopper.put_in_cart(scarce, quantity=2)

    order = await shopper.wait_for_status(await shopper.check_out(), "REJECTED")

    assert scarce["id"] in order["status_reason"]
    assert await shopper.stock(plenty) == 5
    assert await shopper.stock(scarce) == 1


async def test_a_price_change_stops_the_order(shopper: Client, admin: Client, new_product) -> None:
    product = await new_product(price_cents=1000)
    await shopper.put_in_cart(product)
    await admin.ok("PATCH", f"/products/{product['id']}", json={"price_cents": 1500})

    order = await shopper.wait_for_status(await shopper.check_out(), "REJECTED")

    assert (await shopper.send("GET", f"/payments/{order['id']}")).status_code == 404


async def test_cancelling_refunds_and_restores_stock(shopper: Client, new_product) -> None:
    product = await new_product(stock=4)
    await shopper.put_in_cart(product, quantity=4)
    order = await shopper.wait_for_status(await shopper.check_out(), "PAID")

    await shopper.ok("POST", f"/orders/{order['id']}/cancel")

    await shopper.wait_for_status(order, "CANCELLED")
    assert (await shopper.ok("GET", f"/payments/{order['id']}"))["status"] == "REFUNDED"
    assert await eventually(lambda: shopper.stock(product), lambda stock: stock == 4) == 4


async def test_messages_sent_twice_have_one_effect(shopper: Client, new_product) -> None:
    """Replays what happens when a relay dies after publishing and before saving that it did."""
    product = await new_product(stock=10)
    await shopper.put_in_cart(product)
    order = await shopper.wait_for_status(await shopper.check_out(), "PAID")
    await eventually(lambda: shopper.ok("GET", "/notifications"), bool)

    send_again = f"UPDATE outbox SET published_at = NULL WHERE body LIKE '%{order['id']}%'"
    assert run_sql("ordering", send_again).strip() == "UPDATE 3"
    assert run_sql("payments", send_again).strip() == "UPDATE 1"

    async def handled_twice() -> bool:
        logs = compose(
            "logs", "--no-log-prefix", "--since", "30s", "catalog", "ordering", "payments"
        )
        return logs.count("Skipped duplicate message") >= 3

    await eventually(handled_twice, bool)
    assert await shopper.stock(product) == 9
    assert (await shopper.ok("GET", f"/orders/{order['id']}"))["status"] == "PAID"
    assert len(await shopper.ok("GET", "/notifications")) == 1


async def test_checkout_finishes_after_payments_comes_back(shopper: Client, new_product) -> None:
    await shopper.put_in_cart(await new_product())
    compose("stop", "payments")
    try:
        order = await shopper.wait_for_status(await shopper.check_out(), "AWAITING_PAYMENT")
    finally:
        compose("start", "payments")

    await shopper.wait_for_status(order, "PAID", timeout=40)
