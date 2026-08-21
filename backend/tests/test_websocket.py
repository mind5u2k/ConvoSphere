"""Real-time layer: connection registry, fan-out, presence and frame handling.

These tests drive the WebSocket handler with a fake socket rather than a real
network connection. That exercises the whole routing path — frame parsing,
membership checks, persistence, broker fan-out, presence — without the
flakiness of an actual transport.
"""

import asyncio

import pytest
from sqlalchemy import select

from app.models import User
from app.presence import ONLINE
from app.realtime import ConnectionManager
from app.routers.ws import _handle_frame
from tests.conftest import register


class FakeWebSocket:
    """Records everything the server sends and always looks connected."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)

    @property
    def client_state(self):
        from starlette.websockets import WebSocketState

        return WebSocketState.CONNECTED

    def frames_of_type(self, frame_type: str) -> list[dict]:
        return [f for f in self.sent if f.get("type") == frame_type]


async def _load_user(db_session, user_id: str) -> User:
    result = await db_session.execute(select(User).where(User.id == user_id))
    return result.scalar_one()


async def _settle() -> None:
    """Let the in-process broker drain its queue."""
    for _ in range(5):
        await asyncio.sleep(0.01)


# ------------------------------------------------------ connection manager


async def test_connection_manager_registers_and_unregisters():
    manager = ConnectionManager()
    socket = FakeWebSocket()

    await manager.register("user-1", socket)
    assert manager.is_local("user-1")
    assert manager.connection_count() == 1

    was_last = await manager.unregister("user-1", socket)
    assert was_last is True
    assert not manager.is_local("user-1")


async def test_connection_manager_supports_multiple_devices():
    manager = ConnectionManager()
    phone, laptop = FakeWebSocket(), FakeWebSocket()

    await manager.register("user-1", phone)
    await manager.register("user-1", laptop)
    assert manager.connection_count() == 2

    delivered = await manager.send_to_user("user-1", {"type": "hello"})
    assert delivered == 2
    assert phone.sent == laptop.sent == [{"type": "hello"}]

    # Closing one device leaves the user online on the other.
    was_last = await manager.unregister("user-1", phone)
    assert was_last is False
    assert manager.is_local("user-1")


async def test_sending_to_an_unknown_user_delivers_nothing():
    manager = ConnectionManager()
    assert await manager.send_to_user("nobody", {"type": "hello"}) == 0


# ------------------------------------------------------------ frame paths


async def test_ping_returns_pong_and_marks_the_user_online(client, db_session):
    from app.realtime import get_hub

    _, alice, _ = await register(client, "alice")
    user = await _load_user(db_session, alice["id"])
    socket = FakeWebSocket()
    hub = get_hub()

    await _handle_frame(socket, hub, user, {"type": "ping"})

    assert socket.frames_of_type("pong")
    assert (await hub.presence.get(user.id)).status == ONLINE


async def test_unknown_frame_type_returns_an_error(client, db_session):
    from app.realtime import get_hub

    _, alice, _ = await register(client, "alice")
    user = await _load_user(db_session, alice["id"])
    socket = FakeWebSocket()

    await _handle_frame(socket, get_hub(), user, {"type": "nonsense"})

    errors = socket.frames_of_type("error")
    assert errors and errors[0]["code"] == "unknown_frame"


async def test_send_without_content_returns_an_error(client, db_session):
    from app.realtime import get_hub

    _, alice, _ = await register(client, "alice")
    user = await _load_user(db_session, alice["id"])
    socket = FakeWebSocket()

    await _handle_frame(
        socket, get_hub(), user, {"type": "msg.send", "conversation_id": "x"}
    )

    errors = socket.frames_of_type("error")
    assert errors and errors[0]["code"] == "bad_request"


async def test_sending_to_a_conversation_you_are_not_in_is_refused(client, db_session):
    from app.realtime import get_hub

    alice_h, _, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    _, carol, _ = await register(client, "carol")

    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    intruder = await _load_user(db_session, carol["id"])
    socket = FakeWebSocket()

    await _handle_frame(
        socket,
        get_hub(),
        intruder,
        {"type": "msg.send", "conversation_id": conv_id, "content": "hi"},
    )

    errors = socket.frames_of_type("error")
    assert errors and errors[0]["code"] == "forbidden"


# -------------------------------------------------------------- fan-out


async def test_message_is_acked_to_the_sender_and_pushed_to_the_recipient(
    client, db_session
):
    from app.realtime import get_hub

    alice_h, alice, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    hub = get_hub()
    alice_socket, bob_socket = FakeWebSocket(), FakeWebSocket()
    await hub.connections.register(alice["id"], alice_socket)
    await hub.connections.register(bob["id"], bob_socket)

    sender = await _load_user(db_session, alice["id"])
    await _handle_frame(
        alice_socket,
        hub,
        sender,
        {
            "type": "msg.send",
            "conversation_id": conv_id,
            "content": "Hello Bob",
            "client_id": "c-1",
        },
    )
    await _settle()

    acks = alice_socket.frames_of_type("msg.ack")
    assert acks and acks[0]["client_id"] == "c-1" and acks[0]["status"] == "sent"

    delivered = bob_socket.frames_of_type("message.new")
    assert delivered and delivered[0]["message"]["content"] == "Hello Bob"
    assert delivered[0]["sender"]["username"] == "alice"

    # The sender's own devices also receive the message, so multi-device stays in sync.
    assert alice_socket.frames_of_type("message.new")


async def test_group_message_fans_out_to_every_connected_member(client, db_session):
    from app.realtime import get_hub

    alice_h, alice, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    _, carol, _ = await register(client, "carol")

    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={
            "type": "group",
            "name": "Team",
            "member_ids": [bob["id"], carol["id"]],
        },
    )
    conv_id = created.json()["id"]

    hub = get_hub()
    sockets = {}
    for user in (alice, bob, carol):
        socket = FakeWebSocket()
        sockets[user["id"]] = socket
        await hub.connections.register(user["id"], socket)

    sender = await _load_user(db_session, alice["id"])
    await _handle_frame(
        sockets[alice["id"]],
        hub,
        sender,
        {"type": "msg.send", "conversation_id": conv_id, "content": "standup in 5"},
    )
    await _settle()

    for user_id, socket in sockets.items():
        received = socket.frames_of_type("message.new")
        assert received, f"user {user_id} received nothing"
        assert received[0]["message"]["content"] == "standup in 5"


async def test_no_push_notification_when_the_recipient_is_connected(client, db_session):
    from app.notifications import notification_service
    from app.realtime import get_hub

    alice_h, alice, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    hub = get_hub()
    await hub.presence.set_online(bob["id"])
    notification_service.clear()

    sender = await _load_user(db_session, alice["id"])
    await _handle_frame(
        FakeWebSocket(),
        hub,
        sender,
        {"type": "msg.send", "conversation_id": conv_id, "content": "you're here"},
    )
    await _settle()

    assert notification_service.outbox == []


async def test_typing_indicator_reaches_other_members_only(client, db_session):
    from app.realtime import get_hub

    alice_h, alice, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    hub = get_hub()
    alice_socket, bob_socket = FakeWebSocket(), FakeWebSocket()
    await hub.connections.register(alice["id"], alice_socket)
    await hub.connections.register(bob["id"], bob_socket)

    sender = await _load_user(db_session, alice["id"])
    await _handle_frame(
        alice_socket,
        hub,
        sender,
        {"type": "typing", "conversation_id": conv_id, "is_typing": True},
    )
    await _settle()

    assert bob_socket.frames_of_type("typing")
    assert not alice_socket.frames_of_type("typing")


async def test_read_frame_clears_the_unread_count(client, db_session):
    from app.realtime import get_hub

    alice_h, _, _ = await register(client, "alice")
    bob_h, bob, _ = await register(client, "bob")
    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "unread"},
    )
    assert (await client.get("/api/conversations", headers=bob_h)).json()[0][
        "unread_count"
    ] == 1

    reader = await _load_user(db_session, bob["id"])
    await _handle_frame(
        FakeWebSocket(),
        get_hub(),
        reader,
        {"type": "read", "conversation_id": conv_id},
    )

    assert (await client.get("/api/conversations", headers=bob_h)).json()[0][
        "unread_count"
    ] == 0


# ------------------------------------------------------------- rate limit


async def test_rate_limiter_trips_after_the_configured_burst(client, db_session):
    from app.config import settings
    from app.realtime import get_hub
    from app.routers.ws import _send_history

    alice_h, alice, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    _send_history.clear()
    original = settings.message_rate_limit_per_minute
    settings.message_rate_limit_per_minute = 3
    try:
        sender = await _load_user(db_session, alice["id"])
        socket = FakeWebSocket()
        for i in range(5):
            await _handle_frame(
                socket,
                get_hub(),
                sender,
                {
                    "type": "msg.send",
                    "conversation_id": conv_id,
                    "content": f"spam-{i}",
                },
            )
        errors = [
            f for f in socket.frames_of_type("error") if f["code"] == "rate_limited"
        ]
        assert len(errors) == 2
    finally:
        settings.message_rate_limit_per_minute = original
        _send_history.clear()


# ---------------------------------------------------------------- health


async def test_health_endpoint_reports_ok(client):
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "ConvoSphere"


@pytest.mark.parametrize("path", ["/", "/health"])
async def test_public_endpoints_need_no_auth(client, path):
    assert (await client.get(path)).status_code == 200
