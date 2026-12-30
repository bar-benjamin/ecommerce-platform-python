"""Password hashing and token signing. Nothing here touches the database or HTTP."""

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from jwt.algorithms import RSAAlgorithm

from shop_common.auth import ALGORITHM, User


class Passwords:
    """Argon2 is slow on purpose, so it runs in a thread and never blocks the event loop."""

    def __init__(self) -> None:
        self._hasher = PasswordHasher()
        self._dummy_hash = self._hasher.hash(secrets.token_urlsafe())

    async def hash(self, password: str) -> str:
        return await asyncio.to_thread(self._hasher.hash, password)

    async def matches(self, password: str, password_hash: str | None) -> bool:
        """Does the same work for an unknown user, so timing doesn't reveal who has an account."""
        matches = await asyncio.to_thread(self._verify, password_hash or self._dummy_hash, password)
        return matches and password_hash is not None

    def _verify(self, password_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False


class TokenSigner:
    def __init__(self, private_key: bytes, issuer: str, audience: str, lifetime: timedelta) -> None:
        key = load_pem_private_key(private_key, password=None)
        if not isinstance(key, RSAPrivateKey):
            raise TypeError("The signing key must be an RSA private key")
        self._key = key
        self._issuer = issuer
        self._audience = audience
        self.lifetime = lifetime
        public_key = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        self._key_id = hashlib.sha256(public_key["n"].encode()).hexdigest()[:16]
        self.public_keys: dict[str, Any] = {
            "keys": [
                {
                    "kty": "RSA",
                    "n": public_key["n"],
                    "e": public_key["e"],
                    "kid": self._key_id,
                    "use": "sig",
                    "alg": ALGORITHM,
                }
            ]
        }

    def sign(self, user: User) -> str:
        now = datetime.now(UTC)
        claims = {
            "iss": self._issuer,
            "aud": self._audience,
            "sub": str(user.id),
            "email": user.email,
            "role": user.role.value,
            "iat": now,
            "exp": now + self.lifetime,
            "jti": str(uuid4()),
        }
        return jwt.encode(claims, self._key, algorithm=ALGORITHM, headers={"kid": self._key_id})


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> bytes:
    """A fast hash is fine here: the token is random, so nobody can guess it from a list."""
    return hashlib.sha256(token.encode()).digest()
