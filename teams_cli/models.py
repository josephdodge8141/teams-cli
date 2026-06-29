from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime


class ConversationType(enum.Enum):
    DM = "dm"
    GROUP = "group"
    CHANNEL = "channel"


@dataclass
class Message:
    id: str
    conversation_id: str
    sender_name: str
    body: str
    timestamp: datetime
    is_from_user: bool = False


@dataclass
class Conversation:
    id: str
    name: str
    type: ConversationType
    team_name: str | None = None
    last_message: Message | None = None
    unread_count: int = 0


@dataclass
class TitledMessage:
    conversation: Conversation
    messages: list[Message] = field(default_factory=list)
