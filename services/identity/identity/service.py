import logging
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from identity.repository import RefreshTokenRepository, UserRepository
from identity.security import Passwords, TokenSigner, hash_refresh_token, new_refresh_token
from shop_common.auth import Role, User
from shop_common.errors import Conflict, Unauthorized
from shop_common.postgres import Connection, Pool

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


class IdentityService:
    def __init__(
        self, pool: Pool, passwords: Passwords, signer: TokenSigner, refresh_lifetime: timedelta
    ) -> None:
        self._pool = pool
        self._passwords = passwords
        self._signer = signer
        self._refresh_lifetime = refresh_lifetime

    async def register(self, email: str, password: str) -> User:
        user = await self._add_user(email, password, Role.SHOPPER)
        if user is None:
            raise Conflict("An account with this email already exists")
        return user

    async def ensure_admin(self, email: str, password: str) -> None:
        """Creates the first admin. Does nothing when the email is already registered."""
        if await self._add_user(email.lower(), password, Role.ADMIN):
            logger.info("Created the first admin")

    async def log_in(self, email: str, password: str) -> TokenPair:
        async with self._pool.acquire() as connection:
            credentials = await UserRepository(connection).find_credentials(email)

        # The slow hash runs without a database connection, so logins can't drain the pool.
        password_hash = credentials.password_hash if credentials else None
        if not await self._passwords.matches(password, password_hash) or credentials is None:
            raise Unauthorized("The email or password is wrong")

        async with self._pool.acquire() as connection:
            return await self._issue(connection, credentials.user, family_id=uuid4())

    async def refresh(self, refresh_token: str) -> TokenPair:
        """Swaps a refresh token for a new pair. Each token works once.

        A second use means someone copied it, and we can't tell the thief from the owner. So the
        whole family is revoked and both have to log in again.
        """
        token_hash = hash_refresh_token(refresh_token)
        async with self._pool.acquire() as connection, connection.transaction():
            tokens = RefreshTokenRepository(connection)
            stored = await tokens.lock(token_hash)
            if stored is not None and stored.already_used:
                await tokens.revoke_family(stored.family_id)
                logger.warning("Refresh token reuse, revoked family %s", stored.family_id)
            elif stored is not None and stored.is_active:
                await tokens.mark_used(token_hash)
                return await self._issue(connection, stored.user, stored.family_id)
        # Raised after the commit. Raising inside would roll the revocation back.
        raise Unauthorized("The refresh token is invalid or has expired")

    async def log_out(self, refresh_token: str) -> None:
        async with self._pool.acquire() as connection, connection.transaction():
            tokens = RefreshTokenRepository(connection)
            stored = await tokens.lock(hash_refresh_token(refresh_token))
            if stored is not None:
                await tokens.revoke_family(stored.family_id)

    async def _add_user(self, email: str, password: str, role: Role) -> User | None:
        password_hash = await self._passwords.hash(password)
        async with self._pool.acquire() as connection:
            return await UserRepository(connection).add(email, password_hash, role)

    async def _issue(self, connection: Connection, user: User, family_id: UUID) -> TokenPair:
        refresh_token = new_refresh_token()
        await RefreshTokenRepository(connection).add(
            user.id, family_id, hash_refresh_token(refresh_token), self._refresh_lifetime
        )
        return TokenPair(
            access_token=self._signer.sign(user),
            refresh_token=refresh_token,
            expires_in=int(self._signer.lifetime.total_seconds()),
        )
