"""Message broker abstraction.

Every real-time event leaving a backend replica goes through a broker so that
replicas stay decoupled from each other. Two implementations ship here:

``InMemoryBroker``
    Zero-dependency, single-process. The default for local development and
    the test suite.

``RedisBroker``
    Redis Pub/Sub. Any number of backend replicas can subscribe; a message
    published on one replica reaches WebSocket clients attached to all of them.

Swapping in Kafka (as the system design document specifies for production)
means writing a third class against this same three-method interface —
nothing in the routers or the connection manager needs to change.
"""

from __future__ import annotations

import abc
import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable

from app.config import settings

logger = logging.getLogger(__name__)

EventHandler = Callable[[dict], Awaitable[None]]

CHANNEL = "convosphere.events"


class Broker(abc.ABC):
    """Publish/subscribe transport for cross-replica real-time events."""

    @abc.abstractmethod
    async def connect(self) -> None: ...

    @abc.abstractmethod
    async def disconnect(self) -> None: ...

    @abc.abstractmethod
    async def publish(self, event: dict) -> None: ...

    def subscribe(self, handler: EventHandler) -> None:
        self._handler = handler  # type: ignore[attr-defined]


class InMemoryBroker(Broker):
    """Delivers events to handlers inside this process only."""

    def __init__(self) -> None:
        self._handler: EventHandler | None = None
        self._queue: asyncio.Queue[dict] = asyncio.Queue()
        self._task: asyncio.Task | None = None

    async def connect(self) -> None:
        self._task = asyncio.create_task(self._drain())
        logger.info("InMemoryBroker started (single-node mode)")

    async def disconnect(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def publish(self, event: dict) -> None:
        await self._queue.put(event)

    async def _drain(self) -> None:
        while True:
            event = await self._queue.get()
            if self._handler is None:
                continue
            try:
                await self._handler(event)
            except Exception:  # pragma: no cover - defensive
                logger.exception("Broker handler failed")


class RedisBroker(Broker):
    """Fans events out across replicas using Redis Pub/Sub."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._handler: EventHandler | None = None
        self._redis = None
        self._pubsub = None
        self._task: asyncio.Task | None = None

    async def connect(self) -> None:
        import redis.asyncio as aioredis

        self._redis = aioredis.from_url(self._url, decode_responses=True)
        await self._redis.ping()
        self._pubsub = self._redis.pubsub()
        await self._pubsub.subscribe(CHANNEL)
        self._task = asyncio.create_task(self._listen())
        logger.info("RedisBroker connected to %s", self._url)

    async def disconnect(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self._pubsub:
            with contextlib.suppress(Exception):
                await self._pubsub.unsubscribe(CHANNEL)
                await self._pubsub.aclose()
        if self._redis:
            with contextlib.suppress(Exception):
                await self._redis.aclose()

    async def publish(self, event: dict) -> None:
        if self._redis is None:
            raise RuntimeError("RedisBroker.connect() was never awaited")
        await self._redis.publish(CHANNEL, json.dumps(event, default=str))

    async def _listen(self) -> None:
        assert self._pubsub is not None
        async for raw in self._pubsub.listen():
            if raw is None or raw.get("type") != "message":
                continue
            if self._handler is None:
                continue
            try:
                await self._handler(json.loads(raw["data"]))
            except Exception:  # pragma: no cover - defensive
                logger.exception("Broker handler failed")


def create_broker() -> Broker:
    """Pick an implementation based on configuration."""
    if settings.redis_url:
        return RedisBroker(settings.redis_url)
    return InMemoryBroker()
