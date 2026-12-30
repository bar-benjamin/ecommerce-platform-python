"""These tests talk to the running stack through the gateway, like a real client would."""

import asyncio
import os
import subprocess
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from identity.security import TokenSigner
from shop_common.auth import Role, User

ROOT = Path(__file__).parent.parent
GATEWAY = os.environ.get("GATEWAY_URL", "http://localhost:8080")

type Json = dict[str, Any]


def compose(*arguments: str) -> str:
    result = subprocess.run(
        ["docker", "compose", *arguments], cwd=ROOT, check=True, capture_output=True, text=True
    )
    return result.stdout


def run_sql(database: str, sql: str) -> str:
    return compose("exec", "-T", "postgres", "psql", "-U", "postgres", "-d", database, "-Atc", sql)


async def eventually[T](
    check: Callable[[], Awaitable[T]], is_done: Callable[[T], bool], timeout: float = 20
) -> T:
    """Checkout is asynchronous, so tests poll for the result instead of sleeping."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not is_done(value := await check()):
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"Timed out, last value was {value}")
        await asyncio.sleep(0.1)
    return value


class Client:
    """One signed-in user."""

    def __init__(self, http: httpx.AsyncClient, token: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {token}"}

    async def send(self, method: str, path: str, **options: Any) -> httpx.Response:
        headers = self._headers | options.pop("headers", {})
        return await self._http.request(method, f"/api/v1{path}", headers=headers, **options)

    async def ok(self, method: str, path: str, **options: Any) -> Any:
        # Many test shoppers share one address, so they can hit the gateway's limit. Trying again
        # is safe because every request the tests make this way can be repeated.
        for _ in range(40):
            response = await self.send(method, path, **options)
            if response.status_code != 429:
                break
            await asyncio.sleep(0.5)
        assert response.is_success, f"{method} {path}: {response.status_code} {response.text}"
        return response.json() if response.content else None

    async def put_in_cart(self, product: Json, quantity: int = 1) -> None:
        await self.ok("PUT", f"/cart/items/{product['id']}", json={"quantity": quantity})

    async def check_out(self, key: str | None = None) -> Json:
        headers = {"Idempotency-Key": key or str(uuid4())}
        order: Json = await self.ok("POST", "/orders", headers=headers)
        return order

    async def wait_for_status(self, order: Json, *statuses: str, timeout: float = 20) -> Json:
        async def load() -> Json:
            loaded: Json = await self.ok("GET", f"/orders/{order['id']}")
            return loaded

        return await eventually(load, lambda loaded: loaded["status"] in statuses, timeout)

    async def stock(self, product: Json) -> int:
        level = await self.ok("GET", f"/products/{product['id']}/stock")
        stock: int = level["stock"]
        return stock


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=GATEWAY, timeout=15) as client:
        yield client


@pytest.fixture
def sign_in(http: httpx.AsyncClient) -> Callable[..., Client]:
    """Signs tokens with the local key, so tests don't use up the login rate limit."""
    key = (ROOT / ".secrets" / "jwt_private_key.pem").read_bytes()
    signer = TokenSigner(key, "identity", "shop", timedelta(minutes=5))

    def create(role: Role = Role.SHOPPER) -> Client:
        user_id = uuid4()
        return Client(http, signer.sign(User(user_id, f"{user_id}@example.com", role)))

    return create


@pytest.fixture
def shopper(sign_in: Callable[..., Client]) -> Client:
    return sign_in()


@pytest.fixture
def admin(sign_in: Callable[..., Client]) -> Client:
    return sign_in(Role.ADMIN)


@pytest.fixture
def new_product(admin: Client) -> Callable[..., Awaitable[Json]]:
    async def create(stock: int = 10, price_cents: int = 2599) -> Json:
        product: Json = await admin.ok(
            "POST",
            "/products",
            json={
                "name": "Trail jacket",
                "category": "jackets",
                "price_cents": price_cents,
                "stock": stock,
                "attributes": {"waterproof": True, "weight_grams": 310},
            },
        )
        return product

    return create
