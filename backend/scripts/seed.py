"""Seed the database with demo users and conversations.

    python -m scripts.seed

Safe to re-run — existing users are left alone.
"""

import asyncio

from sqlalchemy import select

from app.database import SessionLocal, init_db
from app.models import (
    Conversation,
    ConversationMember,
    ConversationType,
    MemberRole,
    User,
)
from app.security import hash_password

DEMO_PASSWORD = "password123"

DEMO_USERS = [
    ("alice", "alice@example.com", "Alice Nakamura"),
    ("bob", "bob@example.com", "Bob Okafor"),
    ("carol", "carol@example.com", "Carol Mendes"),
    ("dan", "dan@example.com", "Dan Iyer"),
]


async def main() -> None:
    await init_db()

    async with SessionLocal() as db:
        created: dict[str, User] = {}

        for username, email, display_name in DEMO_USERS:
            result = await db.execute(select(User).where(User.username == username))
            user = result.scalar_one_or_none()
            if user is None:
                user = User(
                    username=username,
                    email=email,
                    display_name=display_name,
                    password_hash=hash_password(DEMO_PASSWORD),
                )
                db.add(user)
                print(f"  + created {username}")
            else:
                print(f"  = {username} already exists")
            created[username] = user

        await db.commit()
        for user in created.values():
            await db.refresh(user)

        # One group conversation, if it isn't there already.
        existing = await db.execute(
            select(Conversation).where(Conversation.name == "Engineering")
        )
        if existing.scalar_one_or_none() is None:
            conversation = Conversation(
                type=ConversationType.GROUP,
                name="Engineering",
                created_by=created["alice"].id,
            )
            db.add(conversation)
            await db.flush()
            for username, user in created.items():
                db.add(
                    ConversationMember(
                        conversation_id=conversation.id,
                        user_id=user.id,
                        role=(
                            MemberRole.ADMIN if username == "alice" else MemberRole.MEMBER
                        ),
                    )
                )
            await db.commit()
            print("  + created group 'Engineering' with all four users")
        else:
            print("  = group 'Engineering' already exists")

    print(f"\nDone. Sign in as any of: {', '.join(u[0] for u in DEMO_USERS)}")
    print(f"Password for all demo accounts: {DEMO_PASSWORD}")


if __name__ == "__main__":
    asyncio.run(main())
