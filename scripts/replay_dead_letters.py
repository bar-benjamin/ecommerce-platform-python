"""Puts a service's dead letters back in its queue. Run it after fixing what broke them.

uv run scripts/replay_dead_letters.py ordering
"""

import argparse
import asyncio
from pathlib import Path

import aio_pika
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).parent.parent / ".env", extra="ignore"
    )

    rabbitmq_password: str
    rabbitmq_host: str = "localhost"


async def replay(service: str) -> int:
    settings = Settings()
    connection = await aio_pika.connect(
        host=settings.rabbitmq_host, login="shop", password=settings.rabbitmq_password
    )
    async with connection:
        channel = await connection.channel(on_return_raises=True)
        dead_letters = await channel.get_queue(f"{service}.dead")
        # Counted once, so a message that fails again right away can't keep us here forever.
        waiting = dead_letters.declaration_result.message_count or 0
        for _ in range(waiting):
            letter = await dead_letters.get(fail=False)
            if letter is None:
                break
            await channel.default_exchange.publish(
                aio_pika.Message(
                    body=letter.body,
                    message_id=letter.message_id,
                    type=letter.type,
                    correlation_id=letter.correlation_id,
                    content_type=letter.content_type,
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                ),
                routing_key=service,
            )
            await letter.ack()
        return waiting


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", choices=["catalog", "ordering", "payments", "notifications"])
    print(f"Replayed {asyncio.run(replay(parser.parse_args().service))} messages")
