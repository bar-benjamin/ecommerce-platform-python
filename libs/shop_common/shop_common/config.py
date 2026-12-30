from pydantic import PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceSettings(BaseSettings):
    """Settings every service needs. A missing value stops the service at startup."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)

    jwks_url: str
    jwt_issuer: str = "identity"
    jwt_audience: str = "shop"
    log_level: str = "INFO"


class PostgresSettings(ServiceSettings):
    database_url: PostgresDsn
    database_pool_size: int = 10


class MessagingSettings(ServiceSettings):
    rabbitmq_url: str
