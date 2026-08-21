"""Test fixtures: a throwaway SQLite database and an authenticated client."""

import os
import tempfile

import pytest
import pytest_asyncio

os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DEBUG", "false")
os.environ.pop("REDIS_URL", None)

_db_fd, _db_path = tempfile.mkstemp(suffix=".db")
os.close(_db_fd)
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_db_path}"

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.notifications import notification_service  # noqa: E402


@pytest_asyncio.fixture(autouse=True)
async def fresh_database():
    """Recreate every table before each test so tests cannot leak into each other."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    notification_service.clear()
    yield


@pytest_asyncio.fixture
async def client():
    """An HTTP client wired to the ASGI app with the real lifespan running."""
    from app.broker import InMemoryBroker
    from app.presence import InMemoryPresenceStore
    from app.realtime import RealtimeHub, set_hub

    hub = RealtimeHub(broker=InMemoryBroker(), presence=InMemoryPresenceStore())
    await hub.start()
    set_hub(hub)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    await hub.stop()
    set_hub(None)


@pytest_asyncio.fixture
async def db_session():
    async with SessionLocal() as session:
        yield session


async def register(client: AsyncClient, username: str, password: str = "password123"):
    """Register a user and return (headers, user dict, tokens)."""
    response = await client.post(
        "/api/auth/register",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": password,
            "display_name": username.title(),
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    return headers, data["user"], data


@pytest.fixture
def make_user():
    return register
