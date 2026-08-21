"""User directory and presence lookup."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_user
from app.models import User
from app.realtime import get_hub
from app.schemas import PresencePublic, UserPublic

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserPublic])
async def list_users(
    q: str | None = Query(default=None, max_length=50, description="Search term"),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[UserPublic]:
    """List users other than yourself, optionally filtered by name."""
    stmt = select(User).where(User.id != current_user.id, User.is_active.is_(True))
    if q:
        pattern = f"%{q.lower()}%"
        stmt = stmt.where(
            or_(
                User.username.ilike(pattern),
                User.display_name.ilike(pattern),
            )
        )
    stmt = stmt.order_by(User.display_name).limit(limit)
    result = await db.execute(stmt)
    return [UserPublic.model_validate(u) for u in result.scalars().all()]


@router.get("/{user_id}", response_model=UserPublic)
async def get_user(
    user_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserPublic:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return UserPublic.model_validate(user)


@router.get("/{user_id}/presence", response_model=PresencePublic)
async def get_presence(
    user_id: str, current_user: User = Depends(get_current_user)
) -> PresencePublic:
    record = await get_hub().presence.get(user_id)
    last_seen = (
        datetime.fromtimestamp(record.last_seen, tz=UTC) if record.last_seen else None
    )
    return PresencePublic(user_id=user_id, status=record.status, last_seen=last_seen)
