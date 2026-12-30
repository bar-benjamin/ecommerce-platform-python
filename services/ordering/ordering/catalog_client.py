from dataclasses import dataclass

import httpx

from shop_common.errors import DependencyUnavailable, NotFound


@dataclass(frozen=True, slots=True)
class CatalogProduct:
    id: str
    name: str
    price_cents: int
    currency: str


class CatalogClient:
    def __init__(self, http: httpx.AsyncClient, base_url: str) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")

    async def get_product(self, product_id: str) -> CatalogProduct:
        try:
            response = await self._http.get(f"{self._base_url}/api/v1/products/{product_id}")
            if response.status_code == httpx.codes.NOT_FOUND:
                raise NotFound("No product has this id")
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise DependencyUnavailable("The catalog is not answering, try again soon") from error
        body = response.json()
        return CatalogProduct(body["id"], body["name"], body["price_cents"], body["currency"])
