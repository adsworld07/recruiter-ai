from typing import Any

from pydantic import BaseModel


class ActionLog(BaseModel):
    conversation_id: str | None = None
    role: str
    content: str
    intent: str | None = None
    tool_calls: list[str] | None = None
    blocks: list[dict[str, Any]] | None = None
    # What an answer was about (people, a requirement, a pool question), so a
    # follow-up such as "and Java?" or "what about Rahul?" keeps its subject.
    focus: dict[str, Any] | None = None
