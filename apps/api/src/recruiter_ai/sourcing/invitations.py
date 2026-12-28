"""People the recruiter added who have not applied (D32).

Someone found on LinkedIn or Naukri and added without a resume is held: the application is
created at stage `sourced` and nothing reads or judges it. The person does not
know about the role yet, so the next step is an invitation to apply, which the
recruiter approves like every candidate email (D1, D26). Applying through the
invitation's link (or from the job page with the same email) attaches the
resume to the SAME application, which then goes through the normal pipeline.

Someone found in this workspace's own records ("People you know", D19 as
amended by D35) is held the same way: they applied to another role once, not
to this one. Their invitation says so, and because a resume is already on file
they may apply with it or upload a newer one.

Rules here are deliberately small and shared by the routes, the send task and
the public apply path, so all three refuse the same things.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.candidates import email_hash, normalize_email
from recruiter_ai.domain.enums import ApplicationStage, CandidateSource, PublicJobStatus
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink, SourcingRun
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.infra.settings import get_settings

# Where someone was found, when adding them without a resume holds them until
# they apply. Everything else (CSV, Greenhouse, anyone added with their own
# resume) is read (D20).
HELD_SOURCES = frozenset({"linkedin", "naukri"})

# Matches recruiter_ai.sourcing.rediscovery.REDISCOVERY_SOURCE (not imported: that
# module pulls in the model gateway, and this one is imported by the public
# apply path).
REDISCOVERY_SOURCE = "rediscovery"


def is_held(app: CandidateApplication) -> bool:
    return app.stage == ApplicationStage.SOURCED.value


def is_rediscovered(app: CandidateApplication) -> bool:
    return app.source == REDISCOVERY_SOURCE


def applied_for_this_role(app: CandidateApplication) -> bool:
    """False only for someone added from "People you know" who has not applied
    themselves. `mark_applied` always records a channel when a person applies;
    a rediscovered application without one was added before invitations
    existed (D19 as first shipped) or had its resume uploaded by the recruiter."""
    return not (is_rediscovered(app) and not app.channel)


def came_to_us(app: CandidateApplication) -> bool:
    """They applied for this role themselves, rather than being added by the recruiter."""
    return bool(app.channel) or app.source == CandidateSource.PUBLIC_APPLICATION.value


def invitation_text(
    app: CandidateApplication, *, candidate_name: str | None, role_title: str, organization: str, sender: str,
    company: str | None = None,
) -> tuple[str, str, str]:
    """(subject, body, fixed_block) Recruiter AI starts from for this person's invitation."""
    if is_rediscovered(app):
        return cm.rediscovery_invitation_draft(
            candidate_name=candidate_name, role_title=role_title, organization=organization, sender=sender, company=company
        )
    return cm.apply_invitation_draft(
        candidate_name=candidate_name, role_title=role_title, organization=organization, sender=sender, company=company,
        source_platform=source_platform_of(app),
    )


async def resume_on_file(db, app: CandidateApplication) -> ResumeArtifact | None:
    """The resume the recruiter saw when adding this person from "People you
    know" (the preview recorded which one). None for anyone else, or when that
    resume has since been erased."""
    if not is_rediscovered(app):
        return None
    run = (
        await db.execute(
            select(SourcingRun)
            .join(SourcingCandidateLink, SourcingCandidateLink.sourcing_run_id == SourcingRun.id)
            .where(
                SourcingCandidateLink.application_id == app.id,
                SourcingCandidateLink.organization_id == app.organization_id,
            )
        )
    ).scalars().first()
    shown = ((run.plan_snapshot or {}).get("shown") or {}) if run else {}
    artifact_id = shown.get(str(app.candidate_id))
    if not artifact_id:
        return None
    art = (
        await db.execute(
            select(ResumeArtifact).where(
                ResumeArtifact.id == UUID(artifact_id),
                ResumeArtifact.organization_id == app.organization_id,
                ResumeArtifact.candidate_id == app.candidate_id,
            )
        )
    ).scalar_one_or_none()
    if art is None or not (art.extracted_text or art.s3_key):
        return None
    return art


def should_hold(source_platform: str, *, has_resume: bool) -> bool:
    return source_platform in HELD_SOURCES and not has_resume


def source_platform_of(app: CandidateApplication) -> str | None:
    src = app.source or ""
    return src.split("sourcing:", 1)[1] if src.startswith("sourcing:") else None


def event(app: CandidateApplication, title: str, why: str, data: dict[str, Any] | None = None, *, actor: str) -> TimelineEvent:
    return TimelineEvent(
        organization_id=app.organization_id,
        application_id=app.id,
        twin_run_id=None,
        title=title,
        why=why,
        event_data=data or {},
        sort_key=int(datetime.now(UTC).timestamp()),
        actor=actor,
    )


async def public_job_for(db, app: CandidateApplication):
    from recruiter_ai.domain.models.public_job import PublicJob

    return (
        await db.execute(
            select(PublicJob).where(
                PublicJob.hiring_goal_id == app.hiring_goal_id,
                PublicJob.organization_id == app.organization_id,
            )
        )
    ).scalars().first()


async def why_not_invitable(db, app: CandidateApplication) -> str | None:
    """None when an invitation to apply may be drafted, approved or sent now."""
    if not is_held(app):
        return "They've already applied, so there's nothing to invite them to."
    pj = await public_job_for(db, app)
    if pj is None or pj.status != PublicJobStatus.PUBLISHED.value:
        return "The job page isn't published, so there's nowhere to apply. Publish the job first."
    return None


def apply_link(slug: str, message_id: UUID, source_platform: str | None) -> str:
    base = get_settings().app_url.rstrip("/")
    src = (source_platform or "").lower()
    src_part = f"&src={src}" if src in HELD_SOURCES else ""
    return f"{base}/jobs/{slug}?invite={cm.derive_apply_token(message_id)}{src_part}"


async def set_candidate_email(db, repo, cand: Candidate, email: str) -> str | None:
    """Record an email the recruiter typed. Returns a reason when it can't be used."""
    value = normalize_email(email)
    if "@" not in value or "." not in value.split("@")[-1] or len(value) > 254:
        return "That doesn't look like an email address."
    if cm.emails_match(cand.email, value):
        return None
    hashed = email_hash(value)
    other = await repo.get_candidate_by_email_hash(hashed)
    if other is not None and other.id != cand.id:
        return "Another person in your workspace already has this email. Check it's the right address."
    cand.email = value
    cand.email_hash = hashed
    cand.updated_at = datetime.now(UTC)
    return None


async def live_invitation(db, app: CandidateApplication) -> CandidateMessage | None:
    return (
        await db.execute(
            select(CandidateMessage).where(
                CandidateMessage.application_id == app.id,
                CandidateMessage.organization_id == app.organization_id,
                CandidateMessage.kind == cm.MessageKind.APPLY_INVITATION.value,
                CandidateMessage.status != cm.MessageStatus.CANCELLED.value,
            )
        )
    ).scalar_one_or_none()


async def invitation_for_token(db, token: str) -> CandidateMessage | None:
    """The sent invitation a link belongs to, or None (unknown, cancelled, never sent)."""
    token = (token or "").strip().lower()
    if not token or len(token) > 64:
        return None
    msg = (
        await db.execute(
            select(CandidateMessage).where(
                CandidateMessage.link_token_hash == cm.hash_link_token(token),
                CandidateMessage.kind == cm.MessageKind.APPLY_INVITATION.value,
            )
        )
    ).scalar_one_or_none()
    if msg is None or not cm.may_reach_candidate(msg):
        return None
    return msg


def mark_applied(
    app: CandidateApplication, *, via_invitation: bool, channel: str | None, reused_resume: bool = False
) -> TimelineEvent:
    """The held application becomes a real one; the normal pipeline starts."""
    app.stage = ApplicationStage.APPLIED.value
    app.updated_at = datetime.now(UTC)
    if channel:
        app.channel = channel
    if reused_resume:
        why = "They applied through your invitation with the resume they sent before. I'm reading it now."
    elif via_invitation:
        why = "They applied through your invitation. I'm reading their resume now."
    else:
        why = "They applied from the job page. I'm reading their resume now."
    return event(app, "Applied", why, {"via_invitation": via_invitation, "reused_resume": reused_resume}, actor="candidate")
