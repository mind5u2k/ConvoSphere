"""Authentication: registration, login, token refresh, protected routes."""

from tests.conftest import register


async def test_register_returns_tokens_and_user(client):
    headers, user, tokens = await register(client, "alice")
    assert user["username"] == "alice"
    assert user["display_name"] == "Alice"
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert "password" not in user


async def test_register_rejects_duplicate_username(client):
    await register(client, "alice")
    response = await client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "email": "other@example.com",
            "password": "password123",
        },
    )
    assert response.status_code == 409


async def test_register_rejects_short_password(client):
    response = await client.post(
        "/api/auth/register",
        json={"username": "bob", "email": "bob@example.com", "password": "short"},
    )
    assert response.status_code == 422


async def test_login_succeeds_with_correct_password(client):
    await register(client, "alice")
    response = await client.post(
        "/api/auth/login", json={"username": "alice", "password": "password123"}
    )
    assert response.status_code == 200
    assert response.json()["access_token"]


async def test_login_fails_with_wrong_password(client):
    await register(client, "alice")
    response = await client.post(
        "/api/auth/login", json={"username": "alice", "password": "wrongpassword"}
    )
    assert response.status_code == 401


async def test_login_does_not_leak_whether_user_exists(client):
    await register(client, "alice")
    wrong_password = await client.post(
        "/api/auth/login", json={"username": "alice", "password": "wrongpassword"}
    )
    no_such_user = await client.post(
        "/api/auth/login", json={"username": "nobody", "password": "wrongpassword"}
    )
    assert wrong_password.status_code == no_such_user.status_code == 401
    assert wrong_password.json()["detail"] == no_such_user.json()["detail"]


async def test_me_requires_a_token(client):
    response = await client.get("/api/auth/me")
    assert response.status_code == 401


async def test_me_returns_the_current_user(client):
    headers, user, _ = await register(client, "alice")
    response = await client.get("/api/auth/me", headers=headers)
    assert response.status_code == 200
    assert response.json()["id"] == user["id"]


async def test_refresh_token_issues_a_new_access_token(client):
    _, _, tokens = await register(client, "alice")
    response = await client.post(
        "/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert response.status_code == 200
    assert response.json()["access_token"]


async def test_access_token_is_rejected_by_the_refresh_endpoint(client):
    _, _, tokens = await register(client, "alice")
    response = await client.post(
        "/api/auth/refresh", json={"refresh_token": tokens["access_token"]}
    )
    assert response.status_code == 401
