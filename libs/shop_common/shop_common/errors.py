"""Errors the services raise, and the one place that turns them into HTTP."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class ShopError(Exception):
    status = 500
    title = "Internal error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class Unauthorized(ShopError):
    status = 401
    title = "Unauthorized"


class Forbidden(ShopError):
    status = 403
    title = "Forbidden"


class NotFound(ShopError):
    status = 404
    title = "Not found"


class Conflict(ShopError):
    status = 409
    title = "Conflict"


class DependencyUnavailable(ShopError):
    status = 503
    title = "Dependency unavailable"


async def _to_problem(_: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ShopError)
    return JSONResponse(
        status_code=error.status,
        content={"title": error.title, "status": error.status, "detail": error.detail},
        media_type="application/problem+json",
        headers={"WWW-Authenticate": "Bearer"} if error.status == 401 else None,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ShopError, _to_problem)
