from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from notifications.schemas import Notification
from notifications.service import NotificationService
from shop_common.auth import CurrentUser

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


def _service(request: Request) -> NotificationService:
    service: NotificationService = request.app.state.service
    return service


@router.get("")
async def list_notifications(
    user: CurrentUser,
    service: Annotated[NotificationService, Depends(_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[Notification]:
    return await service.list_for_user(user.id, limit)
