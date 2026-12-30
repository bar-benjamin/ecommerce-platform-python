import logging

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from catalog.schemas import Product

logger = logging.getLogger(__name__)


class ProductCache:
    """Cache-aside storage for product details. Stock is never in here.

    Redis only makes reads faster, so when it fails we log it and read from MongoDB.
    """

    def __init__(self, redis: Redis, ttl_seconds: int) -> None:
        self._redis = redis
        self._ttl_seconds = ttl_seconds

    async def get(self, product_id: str) -> Product | None:
        try:
            cached = await self._redis.get(_key(product_id))
            return Product.model_validate_json(cached) if cached else None
        except (RedisError, ValidationError) as error:
            logger.warning("Product cache read failed: %s", error)
            return None

    async def put(self, product: Product) -> None:
        try:
            await self._redis.set(_key(product.id), product.model_dump_json(), ex=self._ttl_seconds)
        except RedisError as error:
            logger.warning("Product cache write failed: %s", error)

    async def evict(self, product_id: str) -> None:
        try:
            await self._redis.delete(_key(product_id))
        except RedisError as error:
            logger.warning("Product cache eviction failed: %s", error)


def _key(product_id: str) -> str:
    return f"catalog:product:{product_id}"
