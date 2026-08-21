"""ConvoSphere API — application entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.broker import create_broker
from app.config import settings
from app.database import init_db
from app.presence import create_presence_store
from app.realtime import RealtimeHub, get_hub, set_hub
from app.routers import auth, conversations, messages, users, ws

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
)
logger = logging.getLogger("convosphere")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Bring up the database, broker and presence store; tear them down cleanly."""
    await init_db()

    hub = RealtimeHub(broker=create_broker(), presence=create_presence_store())
    await hub.start()
    set_hub(hub)

    mode = "redis" if settings.redis_url else "in-process"
    logger.info("ConvoSphere API ready (broker=%s, env=%s)", mode, settings.environment)

    try:
        yield
    finally:
        await hub.stop()
        set_hub(None)
        logger.info("ConvoSphere API shut down")


app = FastAPI(
    title="ConvoSphere API",
    description="Real-time chat backend — WebSocket messaging, presence and history.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(conversations.router)
app.include_router(messages.router)
app.include_router(ws.router)


@app.get("/health", tags=["ops"])
async def health() -> JSONResponse:
    """Liveness/readiness probe used by Docker, Kubernetes and CI."""
    try:
        hub = get_hub()
        connections = hub.connections.connection_count()
        realtime = "up"
    except RuntimeError:
        connections = 0
        realtime = "starting"

    return JSONResponse(
        {
            "status": "ok",
            "service": settings.app_name,
            "environment": settings.environment,
            "realtime": realtime,
            "broker": "redis" if settings.redis_url else "in-process",
            "active_connections": connections,
        }
    )


@app.get("/", tags=["ops"])
async def root() -> dict:
    return {
        "service": "ConvoSphere API",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
    }
