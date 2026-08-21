"""Conversation CRUD and membership."""

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.deps import get_current_user
from app.models import Conversation, ConversationMember, User
from app.schemas import (
    AddMembersRequest,
    ConversationCreate,
    ConversationPublic,
    MessagePublic,
)
from app.services import (
    add_members,
    assert_membership,
    create_conversation,
    latest_message,
    mark_read,
    unread_count,
)

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


async def _serialize(
    db: AsyncSession, conversation: Conversation, user_id: str
) -> ConversationPublic:
    public = ConversationPublic.model_validate(conversation)
    public.unread_count = await unread_count(db, conversation.id, user_id)
    last = await latest_message(db, conversation.id)
    public.last_message = MessagePublic.model_validate(last) if last else None
    return public


@router.get("", response_model=list[ConversationPublic])
async def list_conversations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ConversationPublic]:
    """Every conversation the caller belongs to, most recently active first."""
    result = await db.execute(
        select(Conversation)
        .join(ConversationMember, ConversationMember.conversation_id == Conversation.id)
        .where(ConversationMember.user_id == current_user.id)
        .options(selectinload(Conversation.members).selectinload(ConversationMember.user))
        .order_by(Conversation.last_message_at.desc())
    )
    conversations = result.scalars().unique().all()
    return [await _serialize(db, c, current_user.id) for c in conversations]


@router.post("", response_model=ConversationPublic, status_code=status.HTTP_201_CREATED)
async def create(
    payload: ConversationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationPublic:
    """Create a 1:1 or group conversation.

    Creating a direct conversation that already exists returns the existing
    one rather than a duplicate.
    """
    conversation = await create_conversation(
        db,
        creator=current_user,
        conv_type=payload.type,
        member_ids=payload.member_ids,
        name=payload.name,
    )
    return await _serialize(db, conversation, current_user.id)


@router.get("/{conversation_id}", response_model=ConversationPublic)
async def get_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationPublic:
    conversation = await assert_membership(db, conversation_id, current_user.id)
    return await _serialize(db, conversation, current_user.id)


@router.post("/{conversation_id}/members", response_model=ConversationPublic)
async def add_conversation_members(
    conversation_id: str,
    payload: AddMembersRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationPublic:
    conversation = await assert_membership(db, conversation_id, current_user.id)
    conversation = await add_members(db, conversation, payload.member_ids)
    return await _serialize(db, conversation, current_user.id)


@router.post("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_conversation_read(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await assert_membership(db, conversation_id, current_user.id)
    await mark_read(db, conversation_id, current_user.id)
