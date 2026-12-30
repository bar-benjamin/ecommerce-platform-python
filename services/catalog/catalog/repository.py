from datetime import UTC, datetime

from bson import ObjectId
from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.client_session import AsyncClientSession

from catalog.database import CURRENCY, Database, Document
from catalog.schemas import CreateProductRequest, Product, ProductQuery

_WITHOUT_STOCK = {"stock": False}


class ProductRepository:
    def __init__(self, database: Database, session: AsyncClientSession | None = None) -> None:
        self._products = database.products
        self._session = session

    async def add(self, request: CreateProductRequest) -> Product:
        document = {
            **request.model_dump(),
            "_id": ObjectId(),
            "currency": CURRENCY,
            "updated_at": datetime.now(UTC),
        }
        await self._products.insert_one(document)
        return _to_product(document)

    async def find(self, product_id: str) -> Product | None:
        document = await self._products.find_one(_by_id(product_id), _WITHOUT_STOCK)
        return _to_product(document) if document else None

    async def find_stock(self, product_id: str) -> int | None:
        document = await self._products.find_one(_by_id(product_id), {"stock": True})
        return document["stock"] if document else None

    async def search(self, query: ProductQuery, limit: int) -> list[Product]:
        """Newest first. The id is the cursor, so page 1000 costs the same as page 1."""
        price = {"$gte": query.min_price_cents, "$lte": query.max_price_cents}
        criteria: Document = {
            "category": query.category,
            "price_cents": {key: value for key, value in price.items() if value is not None},
            "_id": {"$lt": ObjectId(query.cursor)} if query.cursor else None,
        }
        cursor = (
            self._products.find({key: value for key, value in criteria.items() if value})
            .sort("_id", DESCENDING)
            .limit(limit)
        )
        return [_to_product(document) async for document in cursor]

    async def update(self, product_id: str, changes: dict[str, object]) -> Product | None:
        document = await self._products.find_one_and_update(
            _by_id(product_id),
            {"$set": {**changes, "updated_at": datetime.now(UTC)}},
            projection=_WITHOUT_STOCK,
            return_document=ReturnDocument.AFTER,
        )
        return _to_product(document) if document else None

    async def delete(self, product_id: str) -> bool:
        result = await self._products.delete_one(_by_id(product_id))
        return result.deleted_count == 1

    async def adjust_stock(
        self, product_id: str, delta: int, *, expected_price_cents: int | None = None
    ) -> int | None:
        """Changes stock in one atomic step and returns the new level.

        The conditions are part of the update itself. Reading first and writing after would let
        two buyers take the last item. Returns None when nothing matched.
        """
        query = _by_id(product_id)
        if delta < 0:
            query["stock"] = {"$gte": -delta}
        if expected_price_cents is not None:
            query["price_cents"] = expected_price_cents
        document = await self._products.find_one_and_update(
            query,
            {"$inc": {"stock": delta}},
            projection={"stock": True},
            return_document=ReturnDocument.AFTER,
            session=self._session,
        )
        return document["stock"] if document else None


def _by_id(product_id: str) -> Document:
    # An id with the wrong shape can't exist, so it is "not found" and not an error.
    return {"_id": ObjectId(product_id) if ObjectId.is_valid(product_id) else None}


def _to_product(document: Document) -> Product:
    return Product.model_validate({**document, "id": str(document["_id"])})
