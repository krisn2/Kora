"""Taskiq broker configuration (Redis in production, InMemoryBroker in local dev)."""

from taskiq import AsyncBroker, InMemoryBroker
from taskiq_redis import ListQueueBroker
from kora_shared.config import get_settings


def create_broker() -> AsyncBroker:
    settings = get_settings()
    if settings.redis_url:
        return ListQueueBroker(url=settings.redis_url)
    return InMemoryBroker()


broker = create_broker()

