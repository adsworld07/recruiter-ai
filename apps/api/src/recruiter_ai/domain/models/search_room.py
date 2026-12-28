"""Search Room Twin persistence — conversation + message models.

Phase 2A: read-only intelligence.  No mutations, no actions.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from recruiter_ai.domain.models.base import Base


class TwinConversation(Base):
    """One thread of Search Room chat between recruiter and Twin."""

    __tablename__ = "twin_conversations"
    __table_args__ = (
        Index("ix_twin_conversations_goal_user", "hiring_goal_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id"), nullable=False
    )
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class TwinMessage(Base):
    """Single message in a Search Room Twin conversation."""

    __tablename__ = "twin_messages"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user','assistant','system')",
            name="twin_messages_role_check",
        ),
        CheckConstraint(
            "message_type IN ('text','structured')",
            name="twin_messages_type_check",
        ),
        CheckConstraint(
            "feedback_rating IN ('helpful','wrong')",
            name="twin_messages_feedback_rating_check",
        ),
        Index("ix_twin_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("twin_conversations.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    message_type: Mapped[str] = mapped_column(
        String, nullable=False, default="text"
    )
    intent: Mapped[str | None] = mapped_column(String, nullable=True)
    tool_calls: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, nullable=True
    )
    sources: Mapped[list[dict[str, object]] | None] = mapped_column(
        JSONB, nullable=True
    )
    blocks: Mapped[list[dict[str, object]] | None] = mapped_column(
        JSONB, nullable=True
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The recruiter's rating of a Twin answer (chat audit 2.2). A reason, if
    # given, is stored only as a linked pilot_feedback report.
    feedback_rating: Mapped[str | None] = mapped_column(String, nullable=True)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
