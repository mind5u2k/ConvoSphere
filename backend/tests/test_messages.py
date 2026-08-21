"""Messaging: sending, history, pagination, idempotency, unread counts."""

import asyncio

from app.notifications import notification_service
from tests.conftest import register


async def _direct_conversation(client):
    alice_h, alice, _ = await register(client, "alice")
    bob_h, bob, _ = await register(client, "bob")
    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    return alice_h, alice, bob_h, bob, created.json()["id"]


async def test_send_and_read_back_a_message(client):
    alice_h, alice, bob_h, _, conv_id = await _direct_conversation(client)

    sent = await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "Hello Bob"},
    )
    assert sent.status_code == 201
    assert sent.json()["content"] == "Hello Bob"
    assert sent.json()["sender_id"] == alice["id"]

    history = await client.get(f"/api/conversations/{conv_id}/messages", headers=bob_h)
    assert history.status_code == 200
    assert [m["content"] for m in history.json()["messages"]] == ["Hello Bob"]


async def test_non_member_cannot_send(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    carol_h, _, _ = await register(client, "carol")

    response = await client.post(
        "/api/messages",
        headers=carol_h,
        json={"conversation_id": conv_id, "content": "Let me in"},
    )
    assert response.status_code == 403


async def test_non_member_cannot_read_history(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    carol_h, _, _ = await register(client, "carol")

    response = await client.get(f"/api/conversations/{conv_id}/messages", headers=carol_h)
    assert response.status_code == 403


async def test_whitespace_only_message_is_rejected(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    response = await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "   "},
    )
    assert response.status_code == 400


async def test_empty_message_is_rejected_by_validation(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    response = await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": ""},
    )
    assert response.status_code == 422


async def test_client_id_makes_sends_idempotent(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    payload = {
        "conversation_id": conv_id,
        "content": "Only once",
        "client_id": "retry-key-1",
    }

    first = await client.post("/api/messages", headers=alice_h, json=payload)
    second = await client.post("/api/messages", headers=alice_h, json=payload)

    assert first.json()["id"] == second.json()["id"]

    history = await client.get(f"/api/conversations/{conv_id}/messages", headers=alice_h)
    assert len(history.json()["messages"]) == 1


async def test_history_is_returned_oldest_first(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    for i in range(5):
        await client.post(
            "/api/messages",
            headers=alice_h,
            json={"conversation_id": conv_id, "content": f"msg-{i}"},
        )
        await asyncio.sleep(0.01)

    history = await client.get(f"/api/conversations/{conv_id}/messages", headers=alice_h)
    assert [m["content"] for m in history.json()["messages"]] == [
        f"msg-{i}" for i in range(5)
    ]


async def test_history_pagination_with_cursor(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    for i in range(10):
        await client.post(
            "/api/messages",
            headers=alice_h,
            json={"conversation_id": conv_id, "content": f"msg-{i}"},
        )
        await asyncio.sleep(0.01)

    page1 = await client.get(
        f"/api/conversations/{conv_id}/messages?limit=4", headers=alice_h
    )
    body1 = page1.json()
    assert len(body1["messages"]) == 4
    assert body1["has_more"] is True
    assert body1["next_cursor"]
    # Newest four, returned oldest-first within the page.
    assert [m["content"] for m in body1["messages"]] == [
        "msg-6",
        "msg-7",
        "msg-8",
        "msg-9",
    ]

    page2 = await client.get(
        f"/api/conversations/{conv_id}/messages?limit=4&cursor={body1['next_cursor']}",
        headers=alice_h,
    )
    body2 = page2.json()
    assert [m["content"] for m in body2["messages"]] == [
        "msg-2",
        "msg-3",
        "msg-4",
        "msg-5",
    ]


async def test_malformed_cursor_is_rejected(client):
    alice_h, _, _, _, conv_id = await _direct_conversation(client)
    response = await client.get(
        f"/api/conversations/{conv_id}/messages?cursor=not-a-cursor", headers=alice_h
    )
    assert response.status_code == 400


async def test_unread_count_tracks_incoming_messages(client):
    alice_h, _, bob_h, _, conv_id = await _direct_conversation(client)

    for i in range(3):
        await client.post(
            "/api/messages",
            headers=alice_h,
            json={"conversation_id": conv_id, "content": f"msg-{i}"},
        )

    bob_view = await client.get("/api/conversations", headers=bob_h)
    assert bob_view.json()[0]["unread_count"] == 3

    # The sender never has unread messages from themselves.
    alice_view = await client.get("/api/conversations", headers=alice_h)
    assert alice_view.json()[0]["unread_count"] == 0


async def test_marking_read_clears_the_unread_count(client):
    alice_h, _, bob_h, _, conv_id = await _direct_conversation(client)
    await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "unread"},
    )

    marked = await client.post(f"/api/conversations/{conv_id}/read", headers=bob_h)
    assert marked.status_code == 204

    bob_view = await client.get("/api/conversations", headers=bob_h)
    assert bob_view.json()[0]["unread_count"] == 0


async def test_conversation_list_carries_the_last_message(client):
    alice_h, _, bob_h, _, conv_id = await _direct_conversation(client)
    await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "first"},
    )
    await asyncio.sleep(0.01)
    await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "latest"},
    )

    conversations = await client.get("/api/conversations", headers=bob_h)
    assert conversations.json()[0]["last_message"]["content"] == "latest"


async def test_offline_recipients_get_a_push_notification(client):
    alice_h, _, _, bob, conv_id = await _direct_conversation(client)
    notification_service.clear()

    # Nobody is holding a WebSocket, so Bob counts as offline.
    await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "you were away"},
    )

    queued = notification_service.outbox
    assert len(queued) == 1
    assert queued[0].user_id == bob["id"]
    assert queued[0].conversation_id == conv_id


async def test_group_message_reaches_every_member(client):
    alice_h, _, _ = await register(client, "alice")
    bob_h, bob, _ = await register(client, "bob")
    carol_h, carol, _ = await register(client, "carol")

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

    await client.post(
        "/api/messages",
        headers=alice_h,
        json={"conversation_id": conv_id, "content": "standup in 5"},
    )

    for headers in (bob_h, carol_h):
        history = await client.get(
            f"/api/conversations/{conv_id}/messages", headers=headers
        )
        assert [m["content"] for m in history.json()["messages"]] == ["standup in 5"]
