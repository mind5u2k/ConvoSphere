"""Domain services shared by the REST routers and the WebSocket handler.

Keeping send/read logic here means a message sent over HTTP and a message sent
over a WebSocket travel exactly the same code path, so they cannot drift.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models import (
    Conversation,
    ConversationMember,
    ConversationType,
    MemberRole,
    Message,
    MessageType,
    User,
)
from app.notifications import notification_service
from app.presence import ONLINE
from app.realtime import RealtimeHub
from app.schemas import MessagePublic

logger = logging.getLogger(__name__)


# --------------------------------------------------------------- lookups


async def load_conversation(
    db: AsyncSession, conversation_id: str
) -> Conversation | None:
    result = await db.execute(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .options(selectinload(Conversation.members).selectinload(ConversationMember.user))
        # Without this, a Conversation already in the session's identity map
        # keeps its previously loaded ``members`` collection and newly added
        # members are invisible until the session is discarded.
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def get_member_ids(db: AsyncSession, conversation_id: str) -> list[str]:
    result = await db.execute(
        select(ConversationMember.user_id).where(
            ConversationMember.conversation_id == conversation_id
        )
    )
    return [row[0] for row in result.all()]


async def assert_membership(
    db: AsyncSession, conversation_id: str, user_id: str
) -> Conversation:
    """Return the conversation, or raise 404/403 if the user cannot access it."""
    conversation = await load_conversation(db, conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
        )
    if not any(member.user_id == user_id for member in conversation.members):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this conversation",
        )
    return conversation


async def find_direct_conversation(
    db: AsyncSession, user_a: str, user_b: str
) -> Conversation | None:
    """Find an existing 1:1 conversation between two users, if any."""
    subquery = (
        select(ConversationMember.conversation_id)
        .join(Conversation, Conversation.id == ConversationMember.conversation_id)
        .where(
            Conversation.type == ConversationType.DIRECT,
            ConversationMember.user_id.in_([user_a, user_b]),
        )
        .group_by(ConversationMember.conversation_id)
        .having(func.count(func.distinct(ConversationMember.user_id)) == 2)
    )
    result = await db.execute(select(Conversation).where(Conversation.id.in_(subquery)))
    for conversation in result.scalars().all():
        members = await get_member_ids(db, conversation.id)
        if set(members) == {user_a, user_b}:
            return await load_conversation(db, conversation.id)
    return None


# -------------------------------------------------------------- creation


async def create_conversation(
    db: AsyncSession,
    creator: User,
    conv_type: ConversationType,
    member_ids: list[str],
    name: str | None = None,
) -> Conversation:
    unique_ids = list(dict.fromkeys([creator.id, *member_ids]))

    if conv_type == ConversationType.DIRECT and len(unique_ids) != 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A direct conversation needs exactly one other member",
        )
    if len(unique_ids) > settings.max_group_members:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A conversation may hold at most {settings.max_group_members} members",
        )

    existing = await db.execute(select(User.id).where(User.id.in_(unique_ids)))
    found = {row[0] for row in existing.all()}
    missing = set(unique_ids) - found
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown user id(s): {', '.join(sorted(missing))}",
        )

    if conv_type == ConversationType.DIRECT:
        other = next(uid for uid in unique_ids if uid != creator.id)
        duplicate = await find_direct_conversation(db, creator.id, other)
        if duplicate is not None:
            return duplicate

    if conv_type == ConversationType.GROUP and not name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Group conversations require a name",
        )

    conversation = Conversation(type=conv_type, name=name, created_by=creator.id)
    db.add(conversation)
    await db.flush()

    for user_id in unique_ids:
        db.add(
            ConversationMember(
                conversation_id=conversation.id,
                user_id=user_id,
                role=MemberRole.ADMIN if user_id == creator.id else MemberRole.MEMBER,
            )
        )

    await db.commit()
    loaded = await load_conversation(db, conversation.id)
    assert loaded is not None
    return loaded


async def add_members(
    db: AsyncSession, conversation: Conversation, user_ids: list[str]
) -> Conversation:
    if conversation.type != ConversationType.GROUP:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Members can only be added to group conversations",
        )

    existing_ids = set(await get_member_ids(db, conversation.id))
    to_add = [uid for uid in dict.fromkeys(user_ids) if uid not in existing_ids]
    if not to_add:
        return conversation

    if len(existing_ids) + len(to_add) > settings.max_group_members:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"A group may hold at most {settings.max_group_members} members",
        )

    known = await db.execute(select(User.id).where(User.id.in_(to_add)))
    found = {row[0] for row in known.all()}
    missing = set(to_add) - found
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown user id(s): {', '.join(sorted(missing))}",
        )

    for user_id in to_add:
        db.add(ConversationMember(conversation_id=conversation.id, user_id=user_id))
    await db.commit()
    refreshed = await load_conversation(db, conversation.id)
    assert refreshed is not None
    return refreshed


# --------------------------------------------------------------- sending


async def send_message(
    db: AsyncSession,
    hub: RealtimeHub,
    conversation: Conversation,
    sender: User,
    content: str,
    message_type: MessageType = MessageType.TEXT,
    media_url: str | None = None,
    client_id: str | None = None,
) -> Message:
    """Persist a message, fan it out to members, and notify offline members.

    Idempotent on ``client_id``: retrying a send after a dropped connection
    returns the original message instead of creating a duplicate.
    """
    if client_id:
        existing = await db.execute(
            select(Message).where(
                Message.client_id == client_id,
                Message.conversation_id == conversation.id,
                Message.sender_id == sender.id,
            )
        )
        duplicate = existing.scalar_one_or_none()
        if duplicate is not None:
            return duplicate

    content = content.strip()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Message content is empty"
        )
    if len(content) > settings.max_message_length:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Messages are limited to {settings.max_message_length} characters",
        )

    message = Message(
        conversation_id=conversation.id,
        sender_id=sender.id,
        content=content,
        type=message_type,
        media_url=media_url,
        client_id=client_id,
    )
    db.add(message)
    conversation.last_message_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(message)

    await fanout_message(db, hub, conversation, sender, message)
    return message


async def fanout_message(
    db: AsyncSession,
    hub: RealtimeHub,
    conversation: Conversation,
    sender: User,
    message: Message,
) -> None:
    """Push the message to every member and queue pushes for offline ones."""
    member_ids = await get_member_ids(db, conversation.id)
    payload = {
        "type": "message.new",
        "message": MessagePublic.model_validate(message).model_dump(mode="json"),
        "sender": {
            "id": sender.id,
            "username": sender.username,
            "display_name": sender.display_name,
        },
    }

    await hub.deliver(member_ids, payload)

    recipients = [uid for uid in member_ids if uid != sender.id]
    offline: list[str] = []
    for user_id in recipients:
        record = await hub.presence.get(user_id)
        if record.status != ONLINE:
            offline.append(user_id)

    if offline:
        await notification_service.notify_offline(
            offline,
            conversation.id,
            sender.display_name or sender.username,
            message.content,
        )


# ------------------------------------------------------------ read state


async def mark_read(db: AsyncSession, conversation_id: str, user_id: str) -> None:
    result = await db.execute(
        select(ConversationMember).where(
            ConversationMember.conversation_id == conversation_id,
            ConversationMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        return
    member.last_read_at = datetime.now(UTC)
    await db.commit()


async def unread_count(db: AsyncSession, conversation_id: str, user_id: str) -> int:
    result = await db.execute(
        select(ConversationMember.last_read_at).where(
            ConversationMember.conversation_id == conversation_id,
            ConversationMember.user_id == user_id,
        )
    )
    last_read = result.scalar_one_or_none()
    if last_read is None:
        return 0
    count = await db.execute(
        select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id,
            Message.sender_id != user_id,
            Message.created_at > last_read,
        )
    )
    return int(count.scalar_one() or 0)


async def latest_message(db: AsyncSession, conversation_id: str) -> Message | None:
    result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.deleted.is_(False))
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()
