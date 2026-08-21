"""Pydantic request/response schemas — the public API contract."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import ConversationType, MemberRole, MessageType

# ---------------------------------------------------------------- auth


class UserRegister(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str | None = Field(default=None, max_length=100)


class UserLogin(BaseModel):
    username: str
    password: str


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    display_name: str
    avatar_url: str | None = None
    last_seen_at: datetime


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserPublic


class TokenRefreshRequest(BaseModel):
    refresh_token: str


class AccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---------------------------------------------------------- conversations


class ConversationCreate(BaseModel):
    type: ConversationType = ConversationType.DIRECT
    name: str | None = Field(default=None, max_length=150)
    member_ids: list[str] = Field(default_factory=list)


class MemberPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user: UserPublic
    role: MemberRole
    joined_at: datetime


class ConversationPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: ConversationType
    name: str | None
    avatar_url: str | None
    created_by: str
    created_at: datetime
    last_message_at: datetime
    members: list[MemberPublic] = Field(default_factory=list)
    unread_count: int = 0
    last_message: "MessagePublic | None" = None


class AddMembersRequest(BaseModel):
    member_ids: list[str] = Field(min_length=1)


# --------------------------------------------------------------- messages


class MessageCreate(BaseModel):
    conversation_id: str
    content: str = Field(min_length=1, max_length=8000)
    type: MessageType = MessageType.TEXT
    media_url: str | None = None
    client_id: str | None = Field(default=None, max_length=64)


class MessagePublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    client_id: str | None
    conversation_id: str
    sender_id: str
    content: str
    type: MessageType
    media_url: str | None
    edited: bool
    deleted: bool
    created_at: datetime


class MessagePage(BaseModel):
    messages: list[MessagePublic]
    next_cursor: str | None = None
    has_more: bool = False


class MarkReadRequest(BaseModel):
    conversation_id: str


# --------------------------------------------------------------- presence


class PresencePublic(BaseModel):
    user_id: str
    status: str
    last_seen: datetime | None = None


ConversationPublic.model_rebuild()
