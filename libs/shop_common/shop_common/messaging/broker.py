"""RabbitMQ publishing and consuming.

Each service has one queue. A failed message waits in a delay queue and comes back. After the
last delay, or when it can never succeed, it moves to the service's dead-letter queue.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from functools import partial
from typing import Any, Self
from uuid import UUID

import aio_pika
from aio_pika.abc import (
    AbstractIncomingMessage,
    AbstractRobustChannel,
    AbstractRobustConnection,
    AbstractRobustExchange,
    AbstractRobustQueue,
)

from shop_common.messaging.contracts import Message
from shop_common.observability import correlation_id

logger = logging.getLogger(__name__)

EXCHANGE = "shop"
RETRY_DELAYS_SECONDS = (1, 5, 30, 120, 600)
_ATTEMPT_HEADER = "x-attempt"
_PUBLISH_TIMEOUT_SECONDS = 5
_SHUTDOWN_TIMEOUT_SECONDS = 20


@dataclass(frozen=True, slots=True)
class OutgoingMessage:
    id: UUID
    type: str
    body: str
    correlation_id: str


type Handler[M: Message] = Callable[[UUID, M], Awaitable[None]]


class MalformedMessage(Exception):
    """Retrying can't help, so the message goes straight to the dead-letter queue."""


class Handlers:
    """Maps message types to handlers and keeps each pair's types in line."""

    def __init__(self) -> None:
        self._by_type: dict[str, tuple[type[Message], Handler[Any]]] = {}

    def on[M: Message](self, contract: type[M], handler: Handler[M]) -> Self:
        self._by_type[contract.type] = (contract, handler)
        return self

    @property
    def types(self) -> list[str]:
        return list(self._by_type)

    def parse(self, incoming: AbstractIncomingMessage) -> Callable[[], Awaitable[None]]:
        """Returns the call to make, or raises MalformedMessage."""
        try:
            message_id = UUID(incoming.message_id or "")
            contract, handler = self._by_type[incoming.type or ""]
            message = contract.model_validate_json(incoming.body)
        except (KeyError, ValueError) as error:
            raise MalformedMessage(f"Cannot read {incoming.type}") from error
        return partial(handler, message_id, message)


class Broker:
    def __init__(self, connection: AbstractRobustConnection) -> None:
        self._connection = connection
        self._channel: AbstractRobustChannel | None = None
        self._exchange: AbstractRobustExchange | None = None

    @classmethod
    async def connect(cls, url: str) -> Self:
        broker = cls(await aio_pika.connect_robust(url, timeout=10))
        # Publisher confirms: publish() returns only after RabbitMQ has stored the message.
        broker._channel = await broker._connection.channel(
            publisher_confirms=True, on_return_raises=True
        )
        broker._exchange = await _declare_exchange(broker._channel)
        return broker

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._connection.close()

    async def publish(self, message: OutgoingMessage) -> None:
        assert self._exchange is not None
        await self._exchange.publish(
            aio_pika.Message(
                body=message.body.encode(),
                message_id=str(message.id),
                type=message.type,
                correlation_id=message.correlation_id,
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=message.type,
            # An unroutable message raises, so it stays in the outbox until its queue exists.
            mandatory=True,
            timeout=_PUBLISH_TIMEOUT_SECONDS,
        )

    async def consumer(self, queue: str, handlers: Handlers, prefetch: int = 10) -> "Consumer":
        channel = await self._connection.channel(publisher_confirms=True, on_return_raises=True)
        await channel.set_qos(prefetch_count=prefetch)
        return Consumer(channel, queue, handlers)


class Consumer:
    def __init__(self, channel: AbstractRobustChannel, name: str, handlers: Handlers) -> None:
        self._channel = channel
        self._name = name
        self._handlers = handlers
        self._queue: AbstractRobustQueue | None = None
        self._consumer_tag: str | None = None
        self._in_flight: set[asyncio.Task[None]] = set()

    async def __aenter__(self) -> Self:
        self._queue = await self._declare_queues()
        self._consumer_tag = await self._queue.consume(self._receive)
        return self

    async def __aexit__(self, *_: object) -> None:
        """Stops taking new messages, then lets the current ones finish."""
        assert self._queue is not None
        assert self._consumer_tag is not None
        await self._queue.cancel(self._consumer_tag)
        if self._in_flight:
            await asyncio.wait(self._in_flight, timeout=_SHUTDOWN_TIMEOUT_SECONDS)

    async def _declare_queues(self) -> AbstractRobustQueue:
        exchange = await _declare_exchange(self._channel)
        await self._declare_durable(self._dead_letter_queue)
        for delay in RETRY_DELAYS_SECONDS:
            await self._declare_durable(
                self._retry_queue(delay),
                {"x-message-ttl": delay * 1000, **_dead_letter_to(self._name)},
            )
        queue = await self._declare_durable(self._name, _dead_letter_to(self._dead_letter_queue))
        for message_type in self._handlers.types:
            await queue.bind(exchange, routing_key=message_type)
        return queue

    async def _declare_durable(
        self, name: str, arguments: Mapping[str, Any] | None = None
    ) -> AbstractRobustQueue:
        return await self._channel.declare_queue(
            name, durable=True, arguments={"x-queue-type": "quorum", **(arguments or {})}
        )

    @property
    def _dead_letter_queue(self) -> str:
        return f"{self._name}.dead"

    def _retry_queue(self, delay: int) -> str:
        return f"{self._name}.retry.{delay}s"

    async def _receive(self, incoming: AbstractIncomingMessage) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._in_flight.add(task)
        token = correlation_id.set(incoming.correlation_id or "-")
        try:
            await self._handle(incoming)
        finally:
            correlation_id.reset(token)
            self._in_flight.discard(task)

    async def _handle(self, incoming: AbstractIncomingMessage) -> None:
        try:
            handle = self._handlers.parse(incoming)
            await handle()
        except MalformedMessage:
            logger.exception("Message %s can never succeed", incoming.message_id)
            await self._forward(incoming, self._dead_letter_queue, attempt=0)
        except Exception:
            attempt = _attempt(incoming)
            logger.exception("Message %s failed, attempt %d", incoming.message_id, attempt + 1)
            if attempt < len(RETRY_DELAYS_SECONDS):
                target = self._retry_queue(RETRY_DELAYS_SECONDS[attempt])
                await self._forward(incoming, target, attempt + 1)
            else:
                await self._forward(incoming, self._dead_letter_queue, attempt=0)
        # Acknowledge last. A crash before this line means a redelivery, never a lost message.
        await incoming.ack()

    async def _forward(self, incoming: AbstractIncomingMessage, queue: str, attempt: int) -> None:
        await self._channel.default_exchange.publish(
            aio_pika.Message(
                body=incoming.body,
                headers={_ATTEMPT_HEADER: attempt},
                message_id=incoming.message_id,
                type=incoming.type,
                correlation_id=incoming.correlation_id,
                content_type=incoming.content_type,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=queue,
            timeout=_PUBLISH_TIMEOUT_SECONDS,
        )


async def _declare_exchange(channel: AbstractRobustChannel) -> AbstractRobustExchange:
    return await channel.declare_exchange(EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True)


def _dead_letter_to(queue: str) -> dict[str, Any]:
    return {"x-dead-letter-exchange": "", "x-dead-letter-routing-key": queue}


def _attempt(incoming: AbstractIncomingMessage) -> int:
    value = incoming.headers.get(_ATTEMPT_HEADER, 0)
    return value if isinstance(value, int) else 0
