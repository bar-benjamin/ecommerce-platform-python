from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ordering.catalog_client import CatalogClient
from ordering.config import Settings
from ordering.routes import cart_router, order_router
from ordering.saga_handlers import SagaHandlers
from ordering.service import CartService, OrderService
from shop_common.auth import TokenVerifier
from shop_common.messaging.broker import Broker
from shop_common.messaging.outbox import PostgresOutboxStore, outbox_relay
from shop_common.observability import configure_logging
from shop_common.postgres import create_pool
from shop_common.web import create_app, create_http_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("ordering", settings.log_level)
    async with (
        create_http_client() as http,
        create_pool(str(settings.database_url), settings.database_pool_size) as pool,
        await Broker.connect(settings.rabbitmq_url) as broker,
    ):
        app.state.carts = CartService(pool, CatalogClient(http, settings.catalog_url))
        app.state.orders = OrderService(pool)
        app.state.token_verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )
        app.state.readiness_check = lambda: pool.fetchval("SELECT 1")
        async with (
            outbox_relay(PostgresOutboxStore(pool), broker.publish),
            await broker.consumer("ordering", SagaHandlers(pool).handlers()),
        ):
            yield


app = create_app("Ordering", lifespan)
app.include_router(cart_router)
app.include_router(order_router)
