from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from conftest import Client
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from identity.security import TokenSigner
from shop_common.auth import Role, User

PASSWORD = "a long enough password"


async def test_reusing_a_refresh_token_ends_the_whole_session(http: httpx.AsyncClient) -> None:
    account = {"email": f"{uuid4()}@example.com", "password": PASSWORD}
    assert (await http.post("/api/v1/auth/register", json=account)).status_code == 201
    stolen = (await http.post("/api/v1/auth/login", json=account)).json()["refresh_token"]

    async def refresh(token: str) -> httpx.Response:
        return await http.post("/api/v1/auth/refresh", json={"refresh_token": token})

    first = await refresh(stolen)
    assert first.status_code == 200
    assert (await refresh(stolen)).status_code == 401
    assert (await refresh(first.json()["refresh_token"])).status_code == 401


async def test_wrong_password_and_unknown_email_look_the_same(http: httpx.AsyncClient) -> None:
    account = {"email": f"{uuid4()}@example.com", "password": PASSWORD}
    await http.post("/api/v1/auth/register", json=account)

    wrong = await http.post("/api/v1/auth/login", json=account | {"password": "not my password"})
    unknown = await http.post("/api/v1/auth/login", json=account | {"email": "nobody@example.com"})

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_a_token_signed_with_another_key_is_refused(http: httpx.AsyncClient) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    forger = TokenSigner(key, "identity", "shop", timedelta(minutes=5))
    forged = Client(http, forger.sign(User(uuid4(), "admin@example.com", Role.ADMIN)))

    assert (await forged.send("GET", "/orders")).status_code == 401


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "", {"name": "x", "category": "x", "price_cents": 1}),
        ("PATCH", "/{id}", {"price_cents": 1}),
        ("DELETE", "/{id}", None),
        ("POST", "/{id}/stock-adjustments", {"delta": 100}),
    ],
)
async def test_shoppers_cannot_change_the_catalog(
    shopper: Client, new_product, method: str, path: str, body: dict[str, object] | None
) -> None:
    product = await new_product()
    response = await shopper.send(method, f"/products{path.format(id=product['id'])}", json=body)
    assert response.status_code == 403


async def test_an_order_is_invisible_to_other_shoppers(sign_in, new_product) -> None:
    owner, stranger = sign_in(), sign_in()
    await owner.put_in_cart(await new_product())
    order = await owner.wait_for_status(await owner.check_out(), "PAID")

    for method, path in [("GET", ""), ("POST", "/cancel")]:
        response = await stranger.send(method, f"/orders/{order['id']}{path}")
        assert response.status_code == 404
    assert (await stranger.send("GET", f"/payments/{order['id']}")).status_code == 404
