from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status

from identity.schemas import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from identity.security import TokenSigner
from identity.service import IdentityService
from shop_common.auth import CurrentUser

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
keys_router = APIRouter(tags=["keys"])


def _service(request: Request) -> IdentityService:
    service: IdentityService = request.app.state.service
    return service


Service = Annotated[IdentityService, Depends(_service)]


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, service: Service) -> UserResponse:
    user = await service.register(body.email, body.password)
    return UserResponse(id=user.id, email=user.email, role=user.role)


@router.post("/login")
async def log_in(body: LoginRequest, service: Service) -> TokenResponse:
    tokens = await service.log_in(body.email, body.password)
    return TokenResponse.model_validate(tokens, from_attributes=True)


@router.post("/refresh")
async def refresh(body: RefreshRequest, service: Service) -> TokenResponse:
    tokens = await service.refresh(body.refresh_token)
    return TokenResponse.model_validate(tokens, from_attributes=True)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def log_out(body: RefreshRequest, service: Service) -> None:
    await service.log_out(body.refresh_token)


@router.get("/me")
async def me(user: CurrentUser) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, role=user.role)


@keys_router.get("/.well-known/jwks.json")
async def public_keys(request: Request) -> dict[str, Any]:
    signer: TokenSigner = request.app.state.signer
    return signer.public_keys
