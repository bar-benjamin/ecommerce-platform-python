from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from notifications.config import Settings
from notifications.email import LogEmailSender
from notifications.routes import router
from notifications.service import NotificationService
from shop_common.auth import TokenVerifier
from shop_common.messaging.broker import Broker
from shop_common.observability import configure_logging
from shop_common.postgres import create_pool
from shop_common.web import create_app, create_http_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("notifications", settings.log_level)
    async with (
        create_http_client() as http,
        create_pool(str(settings.database_url), settings.database_pool_size) as pool,
        await Broker.connect(settings.rabbitmq_url) as broker,
    ):
        service = NotificationService(pool, LogEmailSender())
        app.state.service = service
        app.state.token_verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )
        app.state.readiness_check = lambda: pool.fetchval("SELECT 1")
        async with await broker.consumer("notifications", service.handlers()):
            yield


app = create_app("Notifications", lifespan)
app.include_router(router)
