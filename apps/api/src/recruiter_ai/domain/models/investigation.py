from datetime import datetime, UTC
from uuid import UUID

from sqlalchemy import String, DateTime, Text, text, Integer, ForeignKey
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class Investigation(Base):
    __tablename__ = "investigations"
    
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    hiring_goal_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    application_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    twin_run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    
    target_type: Mapped[str] = mapped_column(String, nullable=False, server_default="requirement")
    target_requirement_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    question: Mapped[str | None] = mapped_column(String, nullable=True)
    method: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CandidateScreeningResponse(Base):
    __tablename__ = "candidate_screening_responses"
    
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    investigation_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, unique=True)
    application_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    response_text: Mapped[str] = mapped_column(String, nullable=False)
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))

class InvestigationCommunication(Base):
    __tablename__ = "investigation_communications"
    
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    investigation_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    # G-30: SHA-256 of the link token; the token itself is never stored
    # (see communication/screening_links.py).
    secure_token_hash: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    # See CommunicationStatus. Legacy rows may be "prepared" (never sendable).
    status: Mapped[str] = mapped_column(String, nullable=False)
    error_detail: Mapped[str | None] = mapped_column(String, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The email provider's id for the sent email, so a later bounce can find it.
    provider_message_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)

    # T4 (G-04): recruiter authorization. An approval covers exactly one
    # question to exactly one recipient; both are re-checked before sending.
    approved_by_user_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_recipient_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_question_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("screening_questions.id"), nullable=True)
    declined_by_user_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))

class ScreeningSession(Base):
    __tablename__ = "screening_sessions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    hiring_goal_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    application_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False, index=True)
    investigation_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("investigations.id"), nullable=False)
    twin_run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("twin_runs.id"), nullable=False)

    status: Mapped[str] = mapped_column(String, nullable=False, server_default="planned")
    purpose: Mapped[str] = mapped_column(String, nullable=False)
    
    max_questions: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    stopping_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    current_question_index: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class ScreeningQuestion(Base):
    __tablename__ = "screening_questions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    screening_session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("screening_sessions.id"), nullable=False, index=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    application_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    
    question_index: Mapped[int] = mapped_column(Integer, nullable=False)
    question_text: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))

class ScreeningResponse(Base):
    __tablename__ = "screening_responses"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    screening_question_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("screening_questions.id"), nullable=False, unique=True)
    screening_session_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("screening_sessions.id"), nullable=False, index=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    application_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    
    response_text: Mapped[str] = mapped_column(String, nullable=False)
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
