"""MongoDB collections and the indexes behind the queries this service runs."""

from typing import Any

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

type Document = dict[str, Any]
type MongoClient = AsyncMongoClient[Document]
type Database = AsyncDatabase[Document]

CURRENCY = "USD"
_RETENTION_SECONDS = 7 * 24 * 3600


def create_client(url: str) -> MongoClient:
    return AsyncMongoClient(
        url, tz_aware=True, serverSelectionTimeoutMS=5000, uuidRepresentation="standard"
    )


async def create_indexes(database: Database) -> None:
    """Safe to run on every start. MongoDB skips indexes that already exist."""
    await database.products.create_indexes(
        [
            # Equality field first, then the sort field: the index filters and sorts at once.
            IndexModel([("category", ASCENDING), ("_id", DESCENDING)]),
            IndexModel([("category", ASCENDING), ("price_cents", ASCENDING)]),
        ]
    )
    await database.outbox.create_indexes(
        [
            # Only unpublished messages are indexed, so the relay's query stays cheap.
            IndexModel(
                [("created_at", ASCENDING)],
                name="waiting",
                partialFilterExpression={"published": False},
            ),
            # Rows without published_at are ignored by this TTL index and never expire.
            IndexModel([("published_at", ASCENDING)], expireAfterSeconds=_RETENTION_SECONDS),
        ]
    )
    await database.inbox.create_indexes(
        [IndexModel([("processed_at", ASCENDING)], expireAfterSeconds=_RETENTION_SECONDS)]
    )
