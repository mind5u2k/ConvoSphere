"""Presence tracking.

Presence is ephemeral state keyed by user id with a TTL that the client
refreshes via WebSocket heartbeats. If the heartbeats stop, the key expires
and the user is considered offline — no cleanup job required.

Backed by Redis when configured, otherwise an in-process dict with the same
expiry semantics.
"""

from __future__ import annotations

import abc
import time
from dataclasses import dataclass

from app.config import settings

ONLINE = "online"
OFFLINE = "offline"


@dataclass
class PresenceRecord:
    status: str
    last_seen: float


class PresenceStore(abc.ABC):
    @abc.abstractmethod
    async def set_online(self, user_id: str) -> None: ...

    @abc.abstractmethod
    async def heartbeat(self, user_id: str) -> None: ...

    @abc.abstractmethod
    async def set_offline(self, user_id: str) -> None: ...

    @abc.abstractmethod
    async def get(self, user_id: str) -> PresenceRecord: ...

    async def get_many(self, user_ids: list[str]) -> dict[str, PresenceRecord]:
        return {uid: await self.get(uid) for uid in user_ids}

    async def close(self) -> None:  # pragma: no cover - override when needed
        return None


class InMemoryPresenceStore(PresenceStore):
    def __init__(self, ttl: int | None = None) -> None:
        self._ttl = ttl or settings.presence_ttl_seconds
        self._data: dict[str, float] = {}
        self._last_seen: dict[str, float] = {}

    async def set_online(self, user_id: str) -> None:
        now = time.time()
        self._data[user_id] = now + self._ttl
        self._last_seen[user_id] = now

    async def heartbeat(self, user_id: str) -> None:
        await self.set_online(user_id)

    async def set_offline(self, user_id: str) -> None:
        self._data.pop(user_id, None)
        self._last_seen[user_id] = time.time()

    async def get(self, user_id: str) -> PresenceRecord:
        expiry = self._data.get(user_id)
        last_seen = self._last_seen.get(user_id, 0.0)
        if expiry is not None and expiry > time.time():
            return PresenceRecord(ONLINE, last_seen)
        return PresenceRecord(OFFLINE, last_seen)


class RedisPresenceStore(PresenceStore):
    def __init__(self, url: str, ttl: int | None = None) -> None:
        import redis.asyncio as aioredis

        self._redis = aioredis.from_url(url, decode_responses=True)
        self._ttl = ttl or settings.presence_ttl_seconds

    @staticmethod
    def _key(user_id: str) -> str:
        return f"presence:{user_id}"

    @staticmethod
    def _seen_key(user_id: str) -> str:
        return f"last_seen:{user_id}"

    async def set_online(self, user_id: str) -> None:
        now = time.time()
        pipe = self._redis.pipeline()
        pipe.set(self._key(user_id), ONLINE, ex=self._ttl)
        pipe.set(self._seen_key(user_id), str(now))
        await pipe.execute()

    async def heartbeat(self, user_id: str) -> None:
        await self.set_online(user_id)

    async def set_offline(self, user_id: str) -> None:
        pipe = self._redis.pipeline()
        pipe.delete(self._key(user_id))
        pipe.set(self._seen_key(user_id), str(time.time()))
        await pipe.execute()

    async def get(self, user_id: str) -> PresenceRecord:
        status, last_seen = await self._redis.mget(
            self._key(user_id), self._seen_key(user_id)
        )
        return PresenceRecord(
            status or OFFLINE,
            float(last_seen) if last_seen else 0.0,
        )

    async def close(self) -> None:
        await self._redis.aclose()


def create_presence_store() -> PresenceStore:
    if settings.redis_url:
        return RedisPresenceStore(settings.redis_url)
    return InMemoryPresenceStore()
