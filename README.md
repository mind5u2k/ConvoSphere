# ConvoSphere

A real-time chat platform — FastAPI + WebSockets on the backend, React on the front.
1:1 and group messaging, live presence, typing indicators, unread counts, message
history with cursor pagination, and push notifications for offline users.

This is the runnable MVP of the architecture in `../System_Design.html`. Kafka and
Cassandra are not required to run it; the components that would use them sit behind
interfaces (`app/broker.py`, `app/presence.py`) so they can be swapped in without
touching the routers.

---

## Quick start

### Option 1 — Docker Compose (everything, one command)

```bash
docker compose up --build
```

| Service  | URL                          |
| -------- | ---------------------------- |
| App      | http://localhost:3000        |
| API      | http://localhost:8000        |
| API docs | http://localhost:8000/docs   |
| Health   | http://localhost:8000/health |

This starts PostgreSQL, Redis, the API and the UI. Redis being present means the
backend uses Redis Pub/Sub for fan-out, so you can scale to multiple replicas.

### Option 2 — Local, no infrastructure

The backend defaults to SQLite and an in-process broker, so nothing else is needed.

```bash
# Terminal 1 — API
cd backend
pip install -r requirements-dev.txt
python -m scripts.seed          # optional: demo users
uvicorn app.main:app --reload --port 8000

# Terminal 2 — UI
cd frontend
npm install
npm run dev                     # http://localhost:3000
```

The Vite dev server proxies `/api` and `/ws` to port 8000, so there is no CORS
setup to do in development.

### Demo accounts

`python -m scripts.seed` creates four users — **alice**, **bob**, **carol**, **dan** —
all with the password `password123`, plus a group conversation containing all of them.
Open the app in two browser profiles (or one normal and one private window), sign in
as different users, and messages will appear instantly in both.

---

## What works

| Feature                | Detail                                                                    |
| ---------------------- | ------------------------------------------------------------------------- |
| **Authentication**     | Register/login, bcrypt hashing, JWT access + refresh tokens, silent refresh |
| **1:1 messaging**      | Instant delivery over WebSocket; creating a duplicate DM returns the existing one |
| **Group chats**        | Named groups, admin/member roles, add members after creation              |
| **Message history**    | Cursor-paginated, newest-first — the exact access pattern Cassandra serves |
| **Presence**           | Online/offline with TTL heartbeats; broadcast to everyone who shares a conversation |
| **Typing indicators**  | Debounced, auto-expiring after 4s of silence                              |
| **Unread counts**      | Per-member `last_read_at` watermark; badge clears on open                 |
| **Delivery guarantee** | Client-generated `client_id` makes retried sends idempotent               |
| **Offline handling**   | Recipients with no live socket are queued to the notification service     |
| **Reconnection**       | Exponential backoff with jitter; messages typed while down are queued and flushed |
| **Optimistic UI**      | Your message appears immediately, reconciled when the server ACKs         |
| **Rate limiting**      | 120 messages/minute per user (configurable)                              |
| **Access control**     | Every send and every history read verifies conversation membership        |

---

## Architecture

```
Browser  ──WebSocket──►  Connection handler  ──►  Broker  ──►  every replica
   │                     (app/routers/ws.py)     (Redis /      │
   │                              │              in-process)   │
   └────REST────►  Routers  ──►  Services  ──►  Database       ▼
                                    │                     Local sockets
                                    └──►  Notification service (offline users)
```

**One message, end to end:**

1. Sender's frame arrives at whichever replica holds its socket.
2. The replica persists the message and ACKs the sender immediately — the write to
   the database is not on the sender's critical path for perceived latency.
3. It publishes a `deliver` event naming every member of the conversation.
4. Every replica receives that event and pushes to whichever members it holds
   locally. Replicas holding none of them drop it.
5. Members with no live socket anywhere are handed to the notification service.

Sending over REST (`POST /api/messages`) runs the identical service function, so the
two paths cannot drift.

### Layout

```
ConvoSphere/
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI app, lifespan, health probe
│   │   ├── config.py          Environment-driven settings
│   │   ├── database.py        Async engine and session factory
│   │   ├── models.py          SQLAlchemy ORM models
│   │   ├── schemas.py         Pydantic request/response contracts
│   │   ├── security.py        bcrypt hashing, JWT issue/verify
│   │   ├── deps.py            Auth dependency
│   │   ├── services.py        Domain logic shared by REST and WebSocket
│   │   ├── realtime.py        Connection registry + cross-replica routing
│   │   ├── broker.py          Pub/sub abstraction (in-process | Redis | → Kafka)
│   │   ├── presence.py        Presence store (in-process | Redis)
│   │   ├── notifications.py   Offline push dispatch
│   │   └── routers/           auth · users · conversations · messages · ws
│   ├── tests/                 52 tests
│   └── scripts/seed.py        Demo data
├── frontend/
│   └── src/
│       ├── App.jsx            State, socket wiring, optimistic sends
│       ├── api.js             REST client with transparent token refresh
│       ├── ws.js              Socket with heartbeat, backoff, outbound queue
│       └── components/        AuthScreen · Sidebar · ChatWindow · NewConversationModal
├── docker-compose.yml
├── Makefile
└── .github/workflows/ci.yml
```

---

## API

All routes except `/`, `/health`, `/api/auth/register` and `/api/auth/login`
require `Authorization: Bearer <access_token>`.

| Method | Endpoint                                  | Description                        |
| ------ | ----------------------------------------- | ---------------------------------- |
| POST   | `/api/auth/register`                      | Create an account, receive tokens  |
| POST   | `/api/auth/login`                          | Sign in                            |
| POST   | `/api/auth/refresh`                        | Exchange a refresh token           |
| GET    | `/api/auth/me`                             | Current user                       |
| GET    | `/api/users?q=`                            | Search the directory               |
| GET    | `/api/users/{id}/presence`                 | Online status and last seen        |
| GET    | `/api/conversations`                       | Your conversations, most recent first |
| POST   | `/api/conversations`                       | Create a direct or group chat      |
| GET    | `/api/conversations/{id}`                  | One conversation                   |
| POST   | `/api/conversations/{id}/members`          | Add members to a group             |
| POST   | `/api/conversations/{id}/read`             | Clear the unread count             |
| GET    | `/api/conversations/{id}/messages`         | Paginated history                  |
| POST   | `/api/messages`                            | Send (REST fallback)               |
| WS     | `/ws/connect?token=<jwt>`                  | Real-time stream                   |

Interactive docs at `/docs` when the server is running.

### WebSocket frames

**Client → Server**

```jsonc
{ "type": "msg.send", "conversation_id": "…", "content": "hi", "client_id": "uuid" }
{ "type": "typing",   "conversation_id": "…", "is_typing": true }
{ "type": "read",     "conversation_id": "…" }
{ "type": "ping" }
```

**Server → Client**

```jsonc
{ "type": "connected",   "user_id": "…", "ts": 1723200000000 }
{ "type": "msg.ack",     "client_id": "uuid", "message_id": "…", "status": "sent" }
{ "type": "message.new", "message": { … }, "sender": { … } }
{ "type": "typing",      "conversation_id": "…", "user_id": "…", "is_typing": true }
{ "type": "presence",    "user_id": "…", "status": "online" }
{ "type": "pong",        "ts": 1723200000000 }
{ "type": "error",       "code": "forbidden", "detail": "…" }
```

The token goes in the query string because browsers cannot set custom headers on a
WebSocket handshake. It is verified before the socket joins the routing table.

---

## Configuration

Copy `.env.example` to `.env`. Every value has a working default.

| Variable                        | Default                            | Notes                                    |
| ------------------------------- | ---------------------------------- | ---------------------------------------- |
| `DATABASE_URL`                  | `sqlite+aiosqlite:///./convosphere.db` | Swap for a `postgresql+asyncpg://` DSN |
| `REDIS_URL`                     | *(unset)*                          | Unset = in-process broker, single node   |
| `JWT_SECRET`                    | `dev-secret-change-me`             | **Must** be changed in production        |
| `ACCESS_TOKEN_EXPIRE_MINUTES`   | `60`                               |                                          |
| `REFRESH_TOKEN_EXPIRE_DAYS`     | `30`                               |                                          |
| `PRESENCE_TTL_SECONDS`          | `60`                               | Client heartbeats every 25s              |
| `MESSAGE_RATE_LIMIT_PER_MINUTE` | `120`                              | Per user                                 |
| `MAX_GROUP_MEMBERS`             | `5000`                             |                                          |
| `CORS_ORIGINS`                  | `localhost:3000,localhost:5173`    | Comma-separated                          |

---

## Development

```bash
make install    # backend + frontend dependencies
make backend    # API with autoreload on :8000
make frontend   # UI with HMR on :3000
make test       # 52 backend tests
make lint       # ruff
make format     # ruff format + autofix
make seed       # demo users and a group
make up         # full stack via Docker Compose
make down       # stop and wipe volumes
make clean      # remove caches, builds, local database
```

### Tests

```bash
cd backend && pytest -v
```

Covers authentication (including that login does not leak whether an account
exists), conversation access control, pagination boundaries, idempotent sends,
unread-count arithmetic, multi-device delivery, group fan-out, typing routing,
rate limiting, and the offline-notification path.

### Running multiple backend replicas

Fan-out across replicas only works with Redis configured. Remove the `ports:`
mapping from the `backend` service, then:

```bash
docker compose up --scale backend=3
```

Two users landing on different replicas will still see each other's messages —
that is the broker doing its job.

---

## Production notes

This MVP is deliberately not production-complete. Before deploying:

- **Set `JWT_SECRET`** to a real secret from a secrets manager, never an env literal.
- **Replace `create_all` with Alembic migrations** (`app/database.py:init_db`) so
  schema changes are versioned and reversible.
- **Move the rate limiter to Redis** — it is currently per-replica in
  `app/routers/ws.py`, so N replicas means N× the intended limit.
- **Swap the notification service** for a real FCM/APNs dispatcher;
  `app/notifications.py` currently logs to an in-memory outbox.
- **Add end-to-end encryption.** Messages are stored as plaintext today. The
  design document specifies the Signal Protocol; the `content` column is already
  typed to hold ciphertext.
- **Move message storage to Cassandra.** The query patterns in
  `app/routers/messages.py` were written to be Cassandra-compatible: single
  partition by `conversation_id`, clustered descending by `created_at`.
- **Add refresh-token revocation** — a stolen refresh token is currently valid
  for its full 30 days.
- **Terminate TLS** at the load balancer and set `wss://` for the socket.

---

## Licence

MIT
