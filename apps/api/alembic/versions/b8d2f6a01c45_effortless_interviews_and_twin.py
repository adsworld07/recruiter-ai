"""Phases 2 to 4 of the product roadmap (D37): interview plans and panels, one
approval for a set of interview emails, acknowledgements, interview briefs,
hiring manager links, role owners, forwarding addresses, working agreements and
a retention period.

Additive. Every existing role keeps working as it did: no plan, no
acknowledgement, no retention period, and the person who created it as owner.

Revision ID: b8d2f6a01c45
Revises: a7c1e5d90b34
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "b8d2f6a01c45"
down_revision: str | Sequence[str] | None = "a7c1e5d90b34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = "'rejection','interview_invitation','interview_cancellation','general','apply_invitation'"
_NEW_KINDS = "'interview_confirmation','interview_reminder','acknowledgement'"


def _ts(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _fk(name: str, target: str, *, nullable: bool = False, **kw) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target, **kw), nullable=nullable)


def _json(name: str, default: str) -> sa.Column:
    return sa.Column(name, JSONB(), nullable=False, server_default=sa.text(f"'{default}'::jsonb"))


def upgrade() -> None:
    op.add_column("hiring_goals", _fk("owner_user_id", "users.id", nullable=True, ondelete="SET NULL"))
    op.execute("UPDATE hiring_goals SET owner_user_id = created_by")
    op.add_column("hiring_goals", _json("interview_plan", "[]"))
    op.add_column("hiring_goals", _json("dismissed_suggestions", "[]"))
    op.add_column("hiring_goals", sa.Column("inbound_token", sa.String(32), nullable=True))
    op.create_unique_constraint("hiring_goals_inbound_token_key", "hiring_goals", ["inbound_token"])
    op.add_column("public_jobs", sa.Column("acknowledgement", JSONB(), nullable=True))
    op.add_column("organizations", _json("working_agreements", "{}"))
    op.add_column("organizations", sa.Column("retention_months", sa.Integer(), nullable=True))
    op.add_column("organizations", sa.Column("retention_set_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True))
    op.add_column("organizations", _json("inbound_senders", "[]"))
    op.execute("CREATE INDEX ix_resume_artifacts_text_search ON resume_artifacts USING gin (to_tsvector('english', coalesce(extracted_text, '')))")

    op.drop_constraint("candidate_messages_kind_check", "candidate_messages", type_="check")
    op.create_check_constraint("candidate_messages_kind_check", "candidate_messages", f"kind IN ({_KINDS},{_NEW_KINDS})")
    op.add_column("candidate_messages", _ts("send_at", nullable=True))
    op.create_index("uq_candidate_messages_one_acknowledgement", "candidate_messages", ["application_id"], unique=True,
                    postgresql_where=sa.text("kind = 'acknowledgement'"))

    op.add_column("interviews", sa.Column("plan_step", sa.String(36), nullable=True))
    op.add_column("interview_feedback_requests", _ts("asked_at", nullable=True))
    op.execute("UPDATE interview_feedback_requests SET asked_at = created_at")
    op.add_column("interview_notes", _fk("consent_confirmed_by", "users.id", nullable=True))
    op.add_column("interview_notes", _ts("consent_confirmed_at", nullable=True))
    op.add_column("interview_notes", sa.Column("candidate_speaker", sa.Text(), nullable=True))

    op.create_table(
        "interview_panelists",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _fk("organization_id", "organizations.id"),
        _fk("interview_id", "interviews.id"),
        _fk("user_id", "users.id", nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        _ts("created_at"),
    )
    op.create_index("ix_interview_panelists_organization_id", "interview_panelists", ["organization_id"])
    op.create_index("ix_interview_panelists_interview", "interview_panelists", ["interview_id"])

    op.create_table(
        "interview_briefs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _fk("organization_id", "organizations.id"),
        _fk("application_id", "candidate_applications.id"),
        _fk("hiring_goal_id", "hiring_goals.id"),
        sa.Column("note_id", sa.Uuid(), sa.ForeignKey("interview_notes.id"), nullable=False, unique=True),
        _fk("interview_id", "interviews.id", nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        _json("content", "{}"),
        sa.Column("error", sa.Text(), nullable=True),
        _fk("requested_by_user_id", "users.id"),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("status IN ('queued','running','ready','failed')", name="interview_briefs_status_check"),
    )
    op.create_index("ix_interview_briefs_organization_id", "interview_briefs", ["organization_id"])
    op.create_index("ix_interview_briefs_org_app", "interview_briefs", ["organization_id", "application_id"])

    op.create_table(
        "role_review_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _fk("organization_id", "organizations.id"),
        _fk("hiring_goal_id", "hiring_goals.id"),
        sa.Column("reviewer_name", sa.Text(), nullable=False),
        sa.Column("reviewer_email", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        _ts("expires_at"),
        sa.Column("email_state", sa.String(20), nullable=False, server_default="pending"),
        _ts("last_opened_at", nullable=True),
        _fk("created_by_user_id", "users.id"),
        _ts("created_at"),
        sa.CheckConstraint("status IN ('open','revoked')", name="role_review_links_status_check"),
        sa.CheckConstraint("email_state IN ('pending','sent','failed','uncertain')", name="role_review_links_email_state_check"),
    )
    op.create_index("ix_role_review_links_organization_id", "role_review_links", ["organization_id"])
    op.create_index("ix_role_review_links_org_goal", "role_review_links", ["organization_id", "hiring_goal_id"])

    op.create_table(
        "role_review_responses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _fk("organization_id", "organizations.id"),
        _fk("link_id", "role_review_links.id"),
        _fk("application_id", "candidate_applications.id"),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("verdict IN ('yes','no','question')", name="role_review_responses_verdict_check"),
        sa.UniqueConstraint("link_id", "application_id", name="role_review_responses_one_each"),
    )
    op.create_index("ix_role_review_responses_organization_id", "role_review_responses", ["organization_id"])
    op.create_index("ix_role_review_responses_org_app", "role_review_responses", ["organization_id", "application_id"])

    op.create_table(
        "inbound_emails",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _fk("organization_id", "organizations.id"),
        _fk("hiring_goal_id", "hiring_goals.id"),
        sa.Column("provider_email_id", sa.String(100), nullable=False, unique=True),
        sa.Column("sender", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("resumes_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        _ts("created_at"),
        sa.CheckConstraint("status IN ('received','done','refused','failed')", name="inbound_emails_status_check"),
    )
    op.create_index("ix_inbound_emails_organization_id", "inbound_emails", ["organization_id"])
    op.create_index("ix_inbound_emails_org_goal", "inbound_emails", ["organization_id", "hiring_goal_id"])


def downgrade() -> None:
    for table in ("inbound_emails", "role_review_responses", "role_review_links", "interview_briefs", "interview_panelists"):
        op.drop_table(table)
    for column in ("candidate_speaker", "consent_confirmed_at", "consent_confirmed_by"):
        op.drop_column("interview_notes", column)
    op.drop_column("interview_feedback_requests", "asked_at")
    op.drop_column("interviews", "plan_step")
    op.drop_index("uq_candidate_messages_one_acknowledgement", table_name="candidate_messages")
    op.drop_column("candidate_messages", "send_at")
    op.execute(f"DELETE FROM candidate_messages WHERE kind IN ({_NEW_KINDS})")
    op.drop_constraint("candidate_messages_kind_check", "candidate_messages", type_="check")
    op.create_check_constraint("candidate_messages_kind_check", "candidate_messages", f"kind IN ({_KINDS})")
    op.drop_index("ix_resume_artifacts_text_search", table_name="resume_artifacts")
    for column in ("inbound_senders", "retention_set_by", "retention_months", "working_agreements"):
        op.drop_column("organizations", column)
    op.drop_column("public_jobs", "acknowledgement")
    op.drop_constraint("hiring_goals_inbound_token_key", "hiring_goals", type_="unique")
    for column in ("inbound_token", "dismissed_suggestions", "interview_plan", "owner_user_id"):
        op.drop_column("hiring_goals", column)
