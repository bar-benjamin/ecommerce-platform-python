from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from catalog.schemas import (
    AdjustStockRequest,
    CreateProductRequest,
    Product,
    ProductPage,
    ProductQuery,
    StockLevel,
    UpdateProductRequest,
)
from catalog.service import CatalogService
from shop_common.auth import AdminUser

router = APIRouter(prefix="/api/v1/products", tags=["products"])


def _service(request: Request) -> CatalogService:
    service: CatalogService = request.app.state.service
    return service


Service = Annotated[CatalogService, Depends(_service)]


@router.get("")
async def search(query: Annotated[ProductQuery, Query()], service: Service) -> ProductPage:
    return await service.search(query)


@router.get("/{product_id}")
async def get(product_id: str, service: Service) -> Product:
    return await service.get(product_id)


@router.get("/{product_id}/stock")
async def get_stock(product_id: str, service: Service) -> StockLevel:
    return StockLevel(product_id=product_id, stock=await service.get_stock(product_id))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(body: CreateProductRequest, service: Service, _: AdminUser) -> Product:
    return await service.create(body)


@router.patch("/{product_id}")
async def update(
    product_id: str, body: UpdateProductRequest, service: Service, _: AdminUser
) -> Product:
    return await service.update(product_id, body)


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(product_id: str, service: Service, _: AdminUser) -> None:
    await service.delete(product_id)


@router.post("/{product_id}/stock-adjustments")
async def adjust_stock(
    product_id: str, body: AdjustStockRequest, service: Service, _: AdminUser
) -> StockLevel:
    stock = await service.adjust_stock(product_id, body.delta)
    return StockLevel(product_id=product_id, stock=stock)
