from typing import Protocol


class PaymentProvider(Protocol):
    """What we need from a payment company.

    A key makes a call safe to repeat: the same key must never move money twice.
    """

    async def charge(self, idempotency_key: str, amount_cents: int, currency: str) -> str:
        """Takes the money and returns the provider's reference."""

    async def refund(self, idempotency_key: str, provider_reference: str) -> None:
        """Gives the full amount back."""


class FakePaymentProvider:
    """Always succeeds and moves no money. A real provider replaces it in main.py."""

    async def charge(self, idempotency_key: str, amount_cents: int, currency: str) -> str:
        return f"fake_{idempotency_key}"

    async def refund(self, idempotency_key: str, provider_reference: str) -> None:
        return None
