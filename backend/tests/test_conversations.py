"""Conversation creation, access control and membership."""

from tests.conftest import register


async def test_create_direct_conversation(client):
    alice_h, alice, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")

    response = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["type"] == "direct"
    assert {m["user"]["id"] for m in data["members"]} == {alice["id"], bob["id"]}


async def test_creating_the_same_direct_conversation_twice_is_idempotent(client):
    alice_h, _, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")

    payload = {"type": "direct", "member_ids": [bob["id"]]}
    first = await client.post("/api/conversations", headers=alice_h, json=payload)
    second = await client.post("/api/conversations", headers=alice_h, json=payload)

    assert first.json()["id"] == second.json()["id"]


async def test_direct_conversation_requires_exactly_one_other_member(client):
    alice_h, _, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    _, carol, _ = await register(client, "carol")

    response = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"], carol["id"]]},
    )
    assert response.status_code == 400


async def test_create_group_conversation(client):
    alice_h, alice, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    _, carol, _ = await register(client, "carol")

    response = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={
            "type": "group",
            "name": "Design Team",
            "member_ids": [bob["id"], carol["id"]],
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Design Team"
    assert len(data["members"]) == 3
    creator = next(m for m in data["members"] if m["user"]["id"] == alice["id"])
    assert creator["role"] == "admin"


async def test_group_conversation_requires_a_name(client):
    alice_h, _, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")

    response = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "group", "member_ids": [bob["id"]]},
    )
    assert response.status_code == 400


async def test_creating_with_an_unknown_member_fails(client):
    alice_h, _, _ = await register(client, "alice")
    response = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": ["00000000-0000-0000-0000-000000000000"]},
    )
    assert response.status_code == 400


async def test_list_conversations_returns_only_your_own(client):
    alice_h, _, _ = await register(client, "alice")
    bob_h, bob, _ = await register(client, "bob")
    carol_h, carol, _ = await register(client, "carol")

    await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )

    assert len((await client.get("/api/conversations", headers=alice_h)).json()) == 1
    assert len((await client.get("/api/conversations", headers=bob_h)).json()) == 1
    assert len((await client.get("/api/conversations", headers=carol_h)).json()) == 0


async def test_non_member_cannot_read_a_conversation(client):
    alice_h, _, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    carol_h, _, _ = await register(client, "carol")

    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    response = await client.get(f"/api/conversations/{conv_id}", headers=carol_h)
    assert response.status_code == 403


async def test_add_members_to_a_group(client):
    alice_h, _, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    _, carol, _ = await register(client, "carol")

    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "group", "name": "Team", "member_ids": [bob["id"]]},
    )
    conv_id = created.json()["id"]

    response = await client.post(
        f"/api/conversations/{conv_id}/members",
        headers=alice_h,
        json={"member_ids": [carol["id"]]},
    )
    assert response.status_code == 200
    assert len(response.json()["members"]) == 3


async def test_members_cannot_be_added_to_a_direct_conversation(client):
    alice_h, _, _ = await register(client, "alice")
    _, bob, _ = await register(client, "bob")
    _, carol, _ = await register(client, "carol")

    created = await client.post(
        "/api/conversations",
        headers=alice_h,
        json={"type": "direct", "member_ids": [bob["id"]]},
    )
    response = await client.post(
        f"/api/conversations/{created.json()['id']}/members",
        headers=alice_h,
        json={"member_ids": [carol["id"]]},
    )
    assert response.status_code == 400


async def test_user_directory_excludes_yourself(client):
    alice_h, alice, _ = await register(client, "alice")
    await register(client, "bob")

    response = await client.get("/api/users", headers=alice_h)
    assert response.status_code == 200
    ids = [u["id"] for u in response.json()]
    assert alice["id"] not in ids
    assert len(ids) == 1


async def test_user_directory_search(client):
    alice_h, _, _ = await register(client, "alice")
    await register(client, "bob")
    await register(client, "bobby")

    response = await client.get("/api/users?q=bob", headers=alice_h)
    assert {u["username"] for u in response.json()} == {"bob", "bobby"}
