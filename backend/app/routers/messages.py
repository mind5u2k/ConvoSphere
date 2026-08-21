"""Message history and the HTTP send fallback.

Clients normally send over the WebSocket. This REST endpoint exists so a
client with a dead socket (or a server-to-server integration) can still post
a message through exactly the same domain service.
"""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_user
from app.models import Message, User
from app.realtime import get_hub
from app.schemas import MessageCreate, MessagePage, MessagePublic
from app.services import assert_membership, send_message

router = APIRouter(prefix="/api", tags=["messages"])


def _encode_cursor(created_at: datetime, message_id: str) -> str:
    raw = f"{created_at.isoformat()}|{message_id}".encode()
    return urlsafe_b64encode(raw).decode()


def _decode_cursor(cursor: str) -> datetime:
    try:
        raw = urlsafe_b64decode(cursor.encode()).decode()
        return datetime.fromisoformat(raw.split("|", 1)[0])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Malformed cursor"
        ) from exc


@router.get("/conversations/{conversation_id}/messages", response_model=MessagePage)
async def list_messages(
    conversation_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None, description="Opaque pagination cursor"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessagePage:
    """Newest-first page of a conversation's history.

    This is the exact access pattern Cassandra serves natively: one partition
    (``conversation_id``), clustered descending by ``created_at``.
    """
    await assert_membership(db, conversation_id, current_user.id)

    stmt = select(Message).where(Message.conversation_id == conversation_id)
    if cursor:
        stmt = stmt.where(Message.created_at < _decode_cursor(cursor))
    stmt = stmt.order_by(Message.created_at.desc()).limit(limit + 1)

    result = await db.execute(stmt)
    rows = list(result.scalars().all())

    has_more = len(rows) > limit
    rows = rows[:limit]

    next_cursor = (
        _encode_cursor(rows[-1].created_at, rows[-1].id) if rows and has_more else None
    )

    # Return oldest-first so clients can append directly to the view.
    return MessagePage(
        messages=[MessagePublic.model_validate(m) for m in reversed(rows)],
        next_cursor=next_cursor,
        has_more=has_more,
    )


@router.post(
    "/messages", response_model=MessagePublic, status_code=status.HTTP_201_CREATED
)
async def post_message(
    payload: MessageCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessagePublic:
    conversation = await assert_membership(db, payload.conversation_id, current_user.id)
    message = await send_message(
        db,
        get_hub(),
        conversation=conversation,
        sender=current_user,
        content=payload.content,
        message_type=payload.type,
        media_url=payload.media_url,
        client_id=payload.client_id,
    )
    return MessagePublic.model_validate(message)
