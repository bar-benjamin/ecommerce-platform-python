from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from shop_common.auth import Role, User
from shop_common.postgres import Connection


@dataclass(frozen=True, slots=True)
class Credentials:
    user: User
    password_hash: str


@dataclass(frozen=True, slots=True)
class RefreshToken:
    family_id: UUID
    user: User
    already_used: bool
    is_active: bool


class UserRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def add(self, email: str, password_hash: str, role: Role) -> User | None:
        """Returns None when the email is taken."""
        user_id = await self._connection.fetchval(
            """
            INSERT INTO users (email, password_hash, role) VALUES ($1, $2, $3)
            ON CONFLICT (email) DO NOTHING
            RETURNING id
            """,
            email,
            password_hash,
            role.value,
        )
        return User(user_id, email, role) if user_id else None

    async def find_credentials(self, email: str) -> Credentials | None:
        row = await self._connection.fetchrow(
            "SELECT id, email, role, password_hash FROM users WHERE email = $1", email
        )
        if row is None:
            return None
        return Credentials(User(row["id"], row["email"], Role(row["role"])), row["password_hash"])


class RefreshTokenRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def add(
        self, user_id: UUID, family_id: UUID, token_hash: bytes, lifetime: timedelta
    ) -> None:
        await self._connection.execute(
            """
            INSERT INTO refresh_tokens (user_id, family_id, token_hash, expires_at)
            VALUES ($1, $2, $3, now() + $4)
            """,
            user_id,
            family_id,
            token_hash,
            lifetime,
        )

    async def lock(self, token_hash: bytes) -> RefreshToken | None:
        """Locks the row, so two requests can't both use the same token."""
        row = await self._connection.fetchrow(
            """
            SELECT t.family_id,
                   t.used_at IS NOT NULL AS already_used,
                   t.revoked_at IS NULL AND t.expires_at > now() AS is_active,
                   u.id, u.email, u.role
            FROM refresh_tokens t
            JOIN users u ON u.id = t.user_id
            WHERE t.token_hash = $1
            FOR UPDATE OF t
            """,
            token_hash,
        )
        if row is None:
            return None
        user = User(row["id"], row["email"], Role(row["role"]))
        return RefreshToken(row["family_id"], user, row["already_used"], row["is_active"])

    async def mark_used(self, token_hash: bytes) -> None:
        await self._connection.execute(
            "UPDATE refresh_tokens SET used_at = now() WHERE token_hash = $1", token_hash
        )

    async def revoke_family(self, family_id: UUID) -> None:
        await self._connection.execute(
            """
            UPDATE refresh_tokens SET revoked_at = now()
            WHERE family_id = $1 AND revoked_at IS NULL
            """,
            family_id,
        )
