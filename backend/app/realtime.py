"""Real-time hub: local WebSocket registry + cross-replica event routing.

Flow for one message (matching the system design document):

1. Sender's WebSocket frame arrives at whichever replica holds its connection.
2. That replica persists the message and ACKs the sender immediately.
3. It publishes a ``deliver`` event to the broker naming every recipient.
4. Every replica receives the event and pushes the payload to whichever of
   those recipients happen to be connected locally. Replicas holding none of
   them simply drop it.
5. Recipients with no live connection anywhere are handed to the notification
   service for a push alert.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict

from fastapi import WebSocket

from app.broker import Broker
from app.presence import PresenceStore

logger = logging.getLogger(__name__)

# Event types carried over the broker
EVENT_DELIVER = "deliver"
EVENT_PRESENCE = "presence"


class ConnectionManager:
    """Tracks WebSocket connections held by *this* replica."""

    def __init__(self) -> None:
        self._sockets: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def register(self, user_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            self._sockets[user_id].add(websocket)

    async def unregister(self, user_id: str, websocket: WebSocket) -> bool:
        """Remove a socket. Returns True if the user has no sockets left here."""
        async with self._lock:
            sockets = self._sockets.get(user_id)
            if not sockets:
                return True
            sockets.discard(websocket)
            if not sockets:
                self._sockets.pop(user_id, None)
                return True
            return False

    def is_local(self, user_id: str) -> bool:
        return bool(self._sockets.get(user_id))

    def local_user_ids(self) -> list[str]:
        return list(self._sockets.keys())

    def connection_count(self) -> int:
        return sum(len(s) for s in self._sockets.values())

    async def send_to_user(self, user_id: str, payload: dict) -> int:
        """Push a payload to every socket this user has open on this replica."""
        sockets = list(self._sockets.get(user_id, ()))
        delivered = 0
        for socket in sockets:
            try:
                await socket.send_json(payload)
                delivered += 1
            except Exception:
                logger.debug("Dropping dead socket for user %s", user_id)
                await self.unregister(user_id, socket)
        return delivered


class RealtimeHub:
    """Binds the connection manager, the broker and the presence store."""

    def __init__(
        self,
        broker: Broker,
        presence: PresenceStore,
        connections: ConnectionManager | None = None,
    ) -> None:
        self.broker = broker
        self.presence = presence
        self.connections = connections or ConnectionManager()

    async def start(self) -> None:
        self.broker.subscribe(self._on_broker_event)
        await self.broker.connect()

    async def stop(self) -> None:
        await self.broker.disconnect()
        await self.presence.close()

    # ------------------------------------------------------------ publish

    async def deliver(self, recipient_ids: list[str], payload: dict) -> None:
        """Route a payload to a set of users, wherever they are connected."""
        await self.broker.publish(
            {"type": EVENT_DELIVER, "recipients": list(recipient_ids), "payload": payload}
        )

    async def broadcast_presence(
        self, user_id: str, status: str, audience_ids: list[str]
    ) -> None:
        await self.broker.publish(
            {
                "type": EVENT_PRESENCE,
                "recipients": [uid for uid in audience_ids if uid != user_id],
                "payload": {"type": "presence", "user_id": user_id, "status": status},
            }
        )

    # ---------------------------------------------------------- subscribe

    async def _on_broker_event(self, event: dict) -> None:
        recipients = event.get("recipients") or []
        payload = event.get("payload") or {}
        for user_id in recipients:
            if self.connections.is_local(user_id):
                await self.connections.send_to_user(user_id, payload)


# Populated during application startup (app.main.lifespan).
hub: RealtimeHub | None = None


def get_hub() -> RealtimeHub:
    if hub is None:  # pragma: no cover - guarded by app lifespan
        raise RuntimeError("Realtime hub is not initialised")
    return hub


def set_hub(new_hub: RealtimeHub | None) -> None:
    global hub
    hub = new_hub
