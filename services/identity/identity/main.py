from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI

from identity.config import Settings
from identity.routes import keys_router, router
from identity.security import Passwords, TokenSigner
from identity.service import IdentityService
from shop_common.auth import TokenVerifier
from shop_common.observability import configure_logging
from shop_common.postgres import create_pool
from shop_common.web import create_app, create_http_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("identity", settings.log_level)
    signer = TokenSigner(
        settings.jwt_private_key_path.read_bytes(),
        settings.jwt_issuer,
        settings.jwt_audience,
        timedelta(minutes=settings.access_token_minutes),
    )
    async with (
        create_http_client() as http,
        create_pool(str(settings.database_url), settings.database_pool_size) as pool,
    ):
        service = IdentityService(
            pool, Passwords(), signer, timedelta(days=settings.refresh_token_days)
        )
        if settings.first_admin_email and settings.first_admin_password:
            await service.ensure_admin(
                settings.first_admin_email, settings.first_admin_password.get_secret_value()
            )
        app.state.service = service
        app.state.signer = signer
        app.state.token_verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )
        app.state.readiness_check = lambda: pool.fetchval("SELECT 1")
        yield


app = create_app("Identity", lifespan)
app.include_router(router)
app.include_router(keys_router)
