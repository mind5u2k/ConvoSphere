"""WebSocket endpoint — the real-time path.

Frame protocol (JSON envelopes, discriminated by ``type``):

Client → Server
    ``msg.send``   {conversation_id, content, client_id?, type?, media_url?}
    ``typing``     {conversation_id, is_typing}
    ``read``       {conversation_id}
    ``ping``       {}

Server → Client
    ``connected``    {user_id, ts}
    ``msg.ack``      {client_id, message_id, status, ts}
    ``message.new``  {message, sender}
    ``typing``       {conversation_id, user_id, is_typing}
    ``presence``     {user_id, status}
    ``pong``         {ts}
    ``error``        {code, detail}
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from starlette.websockets import WebSocketState

from app.config import settings
from app.database import SessionLocal
from app.models import ConversationMember, MessageType, User
from app.presence import OFFLINE, ONLINE
from app.realtime import get_hub
from app.schemas import MessagePublic
from app.security import TokenError, decode_token
from app.services import assert_membership, get_member_ids, mark_read, send_message

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])

# Close codes
WS_POLICY_VIOLATION = 1008

# --- naive per-user sliding-window rate limiter -------------------------
# Production moves this to Redis so the limit is global rather than per-replica.
_send_history: dict[str, deque[float]] = defaultdict(deque)


def _rate_limited(user_id: str) -> bool:
    window = 60.0
    now = time.time()
    history = _send_history[user_id]
    while history and now - history[0] > window:
        history.popleft()
    if len(history) >= settings.message_rate_limit_per_minute:
        return True
    history.append(now)
    return False


def _now_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


async def _send(websocket: WebSocket, payload: dict) -> None:
    if websocket.client_state == WebSocketState.CONNECTED:
        await websocket.send_json(payload)


async def _error(websocket: WebSocket, code: str, detail: str) -> None:
    await _send(websocket, {"type": "error", "code": code, "detail": detail})


async def _contacts_of(db, user_id: str) -> list[str]:
    """Every user who shares at least one conversation with this user."""
    conv_ids = await db.execute(
        select(ConversationMember.conversation_id).where(
            ConversationMember.user_id == user_id
        )
    )
    ids = [row[0] for row in conv_ids.all()]
    if not ids:
        return []
    peers = await db.execute(
        select(ConversationMember.user_id)
        .where(ConversationMember.conversation_id.in_(ids))
        .distinct()
    )
    return [row[0] for row in peers.all() if row[0] != user_id]


@router.websocket("/ws/connect")
async def websocket_endpoint(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    """Authenticate, register the socket, then pump frames until disconnect.

    The token arrives as a query parameter because browsers cannot set custom
    headers on a WebSocket handshake. It is verified *before* the socket is
    registered, so an unauthenticated peer never joins the routing table.
    """
    if not token:
        await websocket.close(code=WS_POLICY_VIOLATION, reason="Missing token")
        return

    try:
        user_id = decode_token(token, expected_type="access")
    except TokenError as exc:
        await websocket.close(code=WS_POLICY_VIOLATION, reason=str(exc))
        return

    async with SessionLocal() as db:
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user is None or not user.is_active:
            await websocket.close(code=WS_POLICY_VIOLATION, reason="Unknown user")
            return
        contacts = await _contacts_of(db, user.id)

    hub = get_hub()
    await websocket.accept()
    await hub.connections.register(user.id, websocket)
    await hub.presence.set_online(user.id)
    await hub.broadcast_presence(user.id, ONLINE, contacts)
    await _send(websocket, {"type": "connected", "user_id": user.id, "ts": _now_ms()})

    logger.info("ws connected user=%s", user.username)

    try:
        while True:
            frame = await websocket.receive_json()
            await _handle_frame(websocket, hub, user, frame)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("ws error user=%s", user.username)
    finally:
        last_socket = await hub.connections.unregister(user.id, websocket)
        if last_socket:
            await hub.presence.set_offline(user.id)
            await hub.broadcast_presence(user.id, OFFLINE, contacts)
        logger.info("ws disconnected user=%s", user.username)


async def _handle_frame(websocket: WebSocket, hub, user: User, frame: dict) -> None:
    frame_type = (frame or {}).get("type")

    if frame_type == "ping":
        await hub.presence.heartbeat(user.id)
        await _send(websocket, {"type": "pong", "ts": _now_ms()})
        return

    if frame_type == "msg.send":
        await _handle_send(websocket, hub, user, frame)
        return

    if frame_type == "typing":
        await _handle_typing(websocket, hub, user, frame)
        return

    if frame_type == "read":
        conversation_id = frame.get("conversation_id")
        if conversation_id:
            async with SessionLocal() as db:
                await mark_read(db, conversation_id, user.id)
        return

    await _error(websocket, "unknown_frame", f"Unsupported frame type: {frame_type!r}")


async def _handle_send(websocket: WebSocket, hub, user: User, frame: dict) -> None:
    conversation_id = frame.get("conversation_id")
    content = (frame.get("content") or "").strip()
    client_id = frame.get("client_id")

    if not conversation_id or not content:
        await _error(websocket, "bad_request", "conversation_id and content are required")
        return

    if _rate_limited(user.id):
        await _error(
            websocket,
            "rate_limited",
            f"Limit is {settings.message_rate_limit_per_minute} messages per minute",
        )
        return

    try:
        message_type = MessageType(frame.get("message_type", "text"))
    except ValueError:
        message_type = MessageType.TEXT

    async with SessionLocal() as db:
        try:
            conversation = await assert_membership(db, conversation_id, user.id)
        except Exception:
            await _error(websocket, "forbidden", "You cannot post to this conversation")
            return

        message = await send_message(
            db,
            hub,
            conversation=conversation,
            sender=user,
            content=content,
            message_type=message_type,
            media_url=frame.get("media_url"),
            client_id=client_id,
        )

    # The sender is ACKed immediately; the message itself arrives back through
    # the normal fan-out path so every one of the sender's devices stays in sync.
    await _send(
        websocket,
        {
            "type": "msg.ack",
            "client_id": client_id,
            "message_id": message.id,
            "status": "sent",
            "ts": _now_ms(),
            "message": MessagePublic.model_validate(message).model_dump(mode="json"),
        },
    )


async def _handle_typing(websocket: WebSocket, hub, user: User, frame: dict) -> None:
    conversation_id = frame.get("conversation_id")
    if not conversation_id:
        return
    async with SessionLocal() as db:
        member_ids = await get_member_ids(db, conversation_id)
    if user.id not in member_ids:
        return
    await hub.deliver(
        [uid for uid in member_ids if uid != user.id],
        {
            "type": "typing",
            "conversation_id": conversation_id,
            "user_id": user.id,
            "display_name": user.display_name,
            "is_typing": bool(frame.get("is_typing", True)),
        },
    )
