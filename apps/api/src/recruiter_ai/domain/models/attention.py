from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from recruiter_ai.domain.models.base import Base


class AttentionItem(Base):
    """Level-2 recruiter interruption. Created when function cannot be determined."""

    __tablename__ = "attention_items"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=True
    )
    application_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=True
    )
    priority: Mapped[str] = mapped_column(String, nullable=False, default="attention")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String, nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
