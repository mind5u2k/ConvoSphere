"""Notification service.

In production this publishes to the ``chat.notifications`` Kafka topic, where
a dedicated consumer dispatches to FCM / APNs / SNS. For the MVP it logs the
intent and records an in-memory outbox that the test suite can assert against,
keeping the call site identical to what production will use.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


@dataclass
class Notification:
    user_id: str
    conversation_id: str
    title: str
    body: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class NotificationService:
    """Fire-and-forget push notifications for offline recipients."""

    def __init__(self, keep_last: int = 500) -> None:
        self._outbox: list[Notification] = []
        self._keep_last = keep_last

    async def notify_offline(
        self,
        user_ids: list[str],
        conversation_id: str,
        sender_name: str,
        preview: str,
    ) -> list[Notification]:
        """Queue a push for each offline recipient.

        The payload deliberately carries no message content beyond a short
        preview — under end-to-end encryption the server cannot read the body,
        and the real implementation sends only a "new message" signal.
        """
        sent: list[Notification] = []
        for user_id in user_ids:
            note = Notification(
                user_id=user_id,
                conversation_id=conversation_id,
                title=sender_name,
                body=preview[:120],
            )
            self._outbox.append(note)
            sent.append(note)
            logger.info("push queued user=%s conversation=%s", user_id, conversation_id)
        if len(self._outbox) > self._keep_last:
            self._outbox = self._outbox[-self._keep_last :]
        return sent

    @property
    def outbox(self) -> list[Notification]:
        return list(self._outbox)

    def clear(self) -> None:
        self._outbox.clear()


notification_service = NotificationService()
