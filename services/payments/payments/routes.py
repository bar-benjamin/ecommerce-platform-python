from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from payments.schemas import Payment
from payments.service import PaymentService
from shop_common.auth import CurrentUser

router = APIRouter(prefix="/api/v1/payments", tags=["payments"])


def _service(request: Request) -> PaymentService:
    service: PaymentService = request.app.state.service
    return service


@router.get("/{order_id}")
async def get_payment(
    order_id: UUID, user: CurrentUser, service: Annotated[PaymentService, Depends(_service)]
) -> Payment:
    return await service.get(user.id, order_id)
