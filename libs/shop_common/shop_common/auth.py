"""Access token checks. Each service verifies the signature itself and trusts no header."""

import asyncio
import time
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shop_common.errors import DependencyUnavailable, Forbidden, Unauthorized

ALGORITHM = "RS256"
_MIN_SECONDS_BETWEEN_REFRESHES = 10


class Role(StrEnum):
    SHOPPER = "shopper"
    ADMIN = "admin"


@dataclass(frozen=True, slots=True)
class User:
    id: UUID
    email: str
    role: Role


class TokenVerifier:
    """Checks tokens with identity's public keys, which it caches.

    An unknown key id triggers a refetch, so key rotation needs no restart. The refetch is
    limited, otherwise forged key ids could be used to flood identity.
    """

    def __init__(self, http: httpx.AsyncClient, jwks_url: str, issuer: str, audience: str) -> None:
        self._http = http
        self._jwks_url = jwks_url
        self._issuer = issuer
        self._audience = audience
        self._keys: Mapping[str, jwt.PyJWK] = {}
        self._fetched_at = float("-inf")
        self._lock = asyncio.Lock()

    async def verify(self, token: str) -> User:
        try:
            key_id = jwt.get_unverified_header(token).get("kid", "")
            claims = jwt.decode(
                token,
                await self._key(key_id),
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
            return User(UUID(claims["sub"]), claims["email"], Role(claims["role"]))
        except (jwt.InvalidTokenError, KeyError, ValueError) as error:
            raise Unauthorized("The access token is invalid or has expired") from error

    async def _key(self, key_id: str) -> jwt.PyJWK:
        if key_id not in self._keys:
            await self._refresh(key_id)
        if key_id not in self._keys:
            raise Unauthorized("The access token was signed with an unknown key")
        return self._keys[key_id]

    async def _refresh(self, key_id: str) -> None:
        async with self._lock:
            too_soon = time.monotonic() - self._fetched_at < _MIN_SECONDS_BETWEEN_REFRESHES
            if key_id in self._keys or too_soon:
                return
            try:
                response = await self._http.get(self._jwks_url)
                response.raise_for_status()
            except httpx.HTTPError as error:
                raise DependencyUnavailable("Could not load the token signing keys") from error
            keys = jwt.PyJWKSet.from_dict(response.json()).keys
            self._keys = {key.key_id: key for key in keys if key.key_id}
            self._fetched_at = time.monotonic()


_bearer = HTTPBearer(auto_error=False)


async def _current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise Unauthorized("An access token is required")
    verifier: TokenVerifier = request.app.state.token_verifier
    return await verifier.verify(credentials.credentials)


CurrentUser = Annotated[User, Depends(_current_user)]


async def _admin(user: CurrentUser) -> User:
    if user.role is not Role.ADMIN:
        raise Forbidden("Only an admin can do this")
    return user


AdminUser = Annotated[User, Depends(_admin)]
