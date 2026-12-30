from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis

from catalog.cache import ProductCache
from catalog.config import Settings
from catalog.database import create_client, create_indexes
from catalog.messaging import MongoOutboxStore
from catalog.repository import ProductRepository
from catalog.routes import router
from catalog.service import CatalogService
from catalog.stock_handlers import StockHandlers
from shop_common.auth import TokenVerifier
from shop_common.messaging.broker import Broker
from shop_common.messaging.outbox import outbox_relay
from shop_common.observability import configure_logging
from shop_common.web import create_app, create_http_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("catalog", settings.log_level)
    async with (
        create_http_client() as http,
        create_client(settings.mongodb_url) as client,
        Redis.from_url(settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5) as redis,
        await Broker.connect(settings.rabbitmq_url) as broker,
    ):
        database = client[settings.mongodb_database]
        await create_indexes(database)
        app.state.service = CatalogService(
            ProductRepository(database), ProductCache(redis, settings.product_cache_seconds)
        )
        app.state.token_verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )
        app.state.readiness_check = lambda: database.command("ping")
        async with (
            outbox_relay(MongoOutboxStore(database), broker.publish),
            await broker.consumer("catalog", StockHandlers(client, database).handlers()),
        ):
            yield


app = create_app("Catalog", lifespan)
app.include_router(router)
