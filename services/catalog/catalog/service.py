from catalog.cache import ProductCache
from catalog.repository import ProductRepository
from catalog.schemas import (
    CreateProductRequest,
    Product,
    ProductPage,
    ProductQuery,
    UpdateProductRequest,
)
from shop_common.errors import Conflict, NotFound


class CatalogService:
    def __init__(self, products: ProductRepository, cache: ProductCache) -> None:
        self._products = products
        self._cache = cache

    async def create(self, request: CreateProductRequest) -> Product:
        return await self._products.add(request)

    async def get(self, product_id: str) -> Product:
        if cached := await self._cache.get(product_id):
            return cached
        product = _found(await self._products.find(product_id))
        await self._cache.put(product)
        return product

    async def search(self, query: ProductQuery) -> ProductPage:
        # One extra row tells us whether another page exists, without a separate count.
        found = await self._products.search(query, query.limit + 1)
        items = found[: query.limit]
        has_more = len(found) > query.limit
        return ProductPage(items=items, next_cursor=items[-1].id if has_more else None)

    async def update(self, product_id: str, request: UpdateProductRequest) -> Product:
        product = _found(await self._products.update(product_id, request.changes()))
        # Evict after the write. The other order would let a reader cache the old version again.
        await self._cache.evict(product_id)
        return product

    async def delete(self, product_id: str) -> None:
        if not await self._products.delete(product_id):
            raise NotFound("No product has this id")
        await self._cache.evict(product_id)

    async def get_stock(self, product_id: str) -> int:
        return _found(await self._products.find_stock(product_id))

    async def adjust_stock(self, product_id: str, delta: int) -> int:
        stock = await self._products.adjust_stock(product_id, delta)
        if stock is None:
            _found(await self._products.find_stock(product_id))
            raise Conflict("There is not enough stock to remove that many")
        return stock


def _found[T](value: T | None) -> T:
    if value is None:
        raise NotFound("No product has this id")
    return value
