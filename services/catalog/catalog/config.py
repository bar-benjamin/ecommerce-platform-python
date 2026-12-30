from shop_common.config import MessagingSettings


class Settings(MessagingSettings):
    mongodb_url: str
    mongodb_database: str = "catalog"
    redis_url: str
    product_cache_seconds: int = 60
