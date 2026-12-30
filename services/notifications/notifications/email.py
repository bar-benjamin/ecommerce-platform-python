import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class EmailSender(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class LogEmailSender:
    """Writes to the log instead of sending. The address stays out, logs are not private."""

    async def send(self, to: str, subject: str, body: str) -> None:
        logger.info("Email sent: %s", subject)
