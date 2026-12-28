from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    event,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from recruiter_ai.domain.models.base import Base


class TwinRun(Base):
    __tablename__ = "twin_runs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    trigger_event_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    hiring_goal_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=True
    )
    application_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String, nullable=False)
    current_step: Mapped[str | None] = mapped_column(String, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    correlation_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    
    runtime_version: Mapped[str] = mapped_column(String, nullable=False)
    model_config_version: Mapped[str] = mapped_column(String, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String, nullable=False)
    context_snapshot: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    steps: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    evidence_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid), nullable=False, server_default=text("'{}'")
    )
    decision_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    planned_actions: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    policy_results: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    errors: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# Who did a timeline entry (Twin-voice brief, problem 4). The Twin is the Twin's
# own reading, drafting and agreed automatic tasks; the recruiter is a signed-in
# person on the team; a client is the role's client or one of their interviewers
# answering by link; the candidate is the person themselves; the system is
# delivery, calendar and other plumbing that nobody chose in that moment.
ACTORS = ("twin", "recruiter", "client", "candidate", "system")


class TimelineEvent(Base):
    __tablename__ = "timeline_events"
    __table_args__ = (
        Index("ix_timeline_events_application_id_sort", "application_id", "sort_key"),
        Index("ix_timeline_events_org_created", "organization_id", "created_at"),
        CheckConstraint(
            "actor IS NULL OR actor IN ('twin', 'recruiter', 'client', 'candidate', 'system')",
            name="ck_timeline_events_actor",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=False
    )
    twin_run_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("twin_runs.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    why: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid), nullable=False, server_default=text("'{}'")
    )
    event_data: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    # NULL only on rows written before this was recorded, where the record cannot
    # prove who did it ("unknown"). Every new write names one (see the guard below).
    actor: Mapped[str | None] = mapped_column(String, nullable=True)
    sort_key: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class MissingActor(ValueError):
    """A timeline entry was written without saying who did it."""


@event.listens_for(TimelineEvent, "before_insert")
def _every_new_entry_names_its_actor(_mapper, _connection, target: TimelineEvent) -> None:
    # Older rows may be unknown; a new one never is. Failing here makes a write
    # path that forgets fail in its own tests, not quietly in the history.
    if target.actor not in ACTORS:
        raise MissingActor(f"timeline entry {target.title!r} has no actor (one of {', '.join(ACTORS)})")
