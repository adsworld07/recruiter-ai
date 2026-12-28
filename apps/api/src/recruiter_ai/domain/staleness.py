"""Stale Twin assessments after the criteria change (G-28), or under a rule since fixed.

Each Twin run snapshots the requirements version it evaluated against. When
the recruiter confirms new criteria, earlier assessments are flagged as made
against older criteria. Re-evaluation is only ever recruiter-triggered (D13).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import ProcessingJobStatus, RequirementImportance
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.domain.recruiter_decisions import standing_action
from recruiter_ai.domain.repositories import TenantRepository

# Their part in this role is over. Undoing that brings them back here.
OVER = {"reject", "withdrew", "offer_declined", "hired"}

BUSY_JOB_STATUSES = {
    ProcessingJobStatus.QUEUED.value,
    ProcessingJobStatus.RUNNING.value,
    ProcessingJobStatus.RETRY_WAIT.value,
    ProcessingJobStatus.WAITING.value,
}


@dataclass(frozen=True)
class StaleAssessment:
    application_id: UUID
    evaluated_version: int | None


async def stale_assessments(session: AsyncSession, repo: TenantRepository, goal) -> list[StaleAssessment]:
    decisions = (
        await session.execute(
            repo.scoped(
                select(Decision)
                .where(Decision.hiring_goal_id == goal.id, Decision.created_by == "twin")
                .order_by(Decision.created_at.desc()),
                Decision.organization_id,
            )
        )
    ).scalars().all()
    latest: dict[UUID, Decision] = {}
    for d in decisions:
        latest.setdefault(d.application_id, d)
    run_ids = [d.twin_run_id for d in latest.values() if d.twin_run_id]
    runs = {}
    if run_ids:
        runs = {
            r.id: r
            for r in (await session.execute(select(TwinRun).where(TwinRun.id.in_(run_ids)))).scalars().all()
        }
    # Decision policy v5 fixed "an absent must-have never yields ELIGIBLE". Earlier
    # decisions with that exact signature are offered for re-evaluation too; the
    # criteria did not change, so the version check below cannot see them.
    must_have_ids = {
        str(r.id)
        for r in await repo.current_requirements(goal)
        if r.importance == RequirementImportance.MUST_HAVE.value
    }

    # Erased people are never offered for re-evaluation: nothing identifying is
    # left to read, and re-running would recreate a record of them.
    # Nor is anyone turned down, gone or hired: a new read would change nothing for them.
    over = {
        app_id for app_id, d in (await session.execute(
            repo.scoped(
                select(CandidateApplication.id, Decision).join(Decision, Decision.id == CandidateApplication.current_decision_id)
                .where(CandidateApplication.hiring_goal_id == goal.id),
                CandidateApplication.organization_id,
            )
        )).all() if standing_action(d) in OVER
    }
    erased = set(
        (
            await session.execute(
                repo.scoped(
                    select(CandidateApplication.id)
                    .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
                    .where(
                        CandidateApplication.hiring_goal_id == goal.id,
                        Candidate.pii_cleared_at.is_not(None),
                    ),
                    CandidateApplication.organization_id,
                )
            )
        ).scalars().all()
    )

    stale: list[StaleAssessment] = []
    for app_id, d in latest.items():
        if app_id in erased or app_id in over:
            continue
        run = runs.get(d.twin_run_id)
        snapshot = (run.context_snapshot or {}) if run else {}
        version = snapshot.get("requirements_version") if run else None
        evaluated = int(version) if version is not None else None
        intent = snapshot.get("intent_version")
        if intent is not None and int(intent) != goal.intent_version:
            # The role itself changed (e.g. the recruiter set its function).
            stale.append(StaleAssessment(application_id=app_id, evaluated_version=evaluated))
        elif version is None or int(version) != goal.requirements_version:
            stale.append(StaleAssessment(application_id=app_id, evaluated_version=evaluated))
        elif d.lane == "2" and (d.function_state or {}).get("function_match") == "known_mismatch":
            # Policy v6 (D18): a different background belongs in recruiter
            # review, not in "needs a question answered".
            stale.append(StaleAssessment(application_id=app_id, evaluated_version=evaluated))
        elif (
            d.lane == "5" and (d.function_state or {}).get("function_match") != "known_match"
            and must_have_ids and all((d.requirement_states or {}).get(r) == "supported" for r in must_have_ids)
        ):
            # Policy v7: every must-have was met and only the function was open,
            # but answering a question put them on hold.
            stale.append(StaleAssessment(application_id=app_id, evaluated_version=evaluated))
        elif d.eligibility_status == "eligible" and any(
            state == "absent" and req_id in must_have_ids for req_id, state in (d.requirement_states or {}).items()
        ):
            stale.append(StaleAssessment(application_id=app_id, evaluated_version=evaluated))
    return stale


async def busy_application_ids(session: AsyncSession, repo: TenantRepository, application_ids: list[UUID]) -> set[UUID]:
    if not application_ids:
        return set()
    rows = (
        await session.execute(
            repo.scoped(
                select(CandidateProcessingJob.application_id).where(
                    CandidateProcessingJob.application_id.in_(application_ids),
                    CandidateProcessingJob.status.in_(BUSY_JOB_STATUSES),
                ),
                CandidateProcessingJob.organization_id,
            )
        )
    ).scalars().all()
    return set(rows)


# Why a drafted question was put aside. Only this one is written afresh by the
# next read: "Don't send" and an ended process stay final (D16).
READ_AGAIN = "Set aside: read again"


async def already_asked(session: AsyncSession, application_id: UUID) -> bool:
    """Whether they have had their one question (D16): sent, waiting, or turned
    down by the recruiter. A draft set aside only to read them again is not one."""
    from recruiter_ai.domain.models.investigation import Investigation, ScreeningSession

    rows = (await session.execute(
        select(ScreeningSession.stopping_reason)
        .select_from(Investigation).outerjoin(ScreeningSession, ScreeningSession.investigation_id == Investigation.id)
        .where(Investigation.application_id == application_id))).scalars().all()
    return any(reason != READ_AGAIN for reason in rows)


async def release_unapproved_screening(
    session: AsyncSession, repo: TenantRepository, application_ids: list[UUID], *, actor_user_id: UUID, actor_label: str,
    because: str = "asked for a re-evaluation", read_again: bool = True,
) -> set[UUID]:
    """Re-evaluation of someone parked only on a DRAFT screening question.

    Such a person is "waiting", which used to make re-evaluation skip them, so
    the recruiter was offered a re-evaluation that could never run. Nothing has
    been sent, so the draft is withdrawn (recorded as declined by the
    recruiter who asked for the re-evaluation) and the person can be re-read.
    Anyone whose question was approved, is sending or was sent is left alone:
    they may already have been contacted. Returns the released application ids.
    """
    from datetime import UTC, datetime

    from recruiter_ai.domain.enums import CommunicationStatus, InvestigationStatus, ScreeningSessionStatus
    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication, ScreeningSession
    from recruiter_ai.domain.models.twin_run import TimelineEvent

    if not application_ids:
        return set()
    waiting = (
        await session.execute(
            repo.scoped(
                select(CandidateProcessingJob).where(
                    CandidateProcessingJob.application_id.in_(application_ids),
                    CandidateProcessingJob.status == ProcessingJobStatus.WAITING.value,
                ),
                CandidateProcessingJob.organization_id,
            )
        )
    ).scalars().all()
    released: set[UUID] = set()
    now = datetime.now(UTC)
    drafts = {CommunicationStatus.PENDING_APPROVAL.value, CommunicationStatus.DECLINED.value, "prepared"}
    for job in waiting:
        invs = (
            await session.execute(
                repo.scoped(
                    select(Investigation).where(Investigation.application_id == job.application_id),
                    Investigation.organization_id,
                )
            )
        ).scalars().all()
        inv_ids = [i.id for i in invs]
        comms = (
            await session.execute(
                select(InvestigationCommunication).where(InvestigationCommunication.investigation_id.in_(inv_ids))
            )
        ).scalars().all() if inv_ids else []
        if any(c.status not in drafts for c in comms):
            continue  # approved, sending, sent or failed: a recruiter already acted
        drafted = {c.investigation_id for c in comms if c.status == CommunicationStatus.PENDING_APPROVAL.value}
        if read_again and drafted:
            for s in (await session.execute(select(ScreeningSession).where(ScreeningSession.investigation_id.in_(drafted)))).scalars():
                s.status, s.stopping_reason = ScreeningSessionStatus.CANCELLED.value, READ_AGAIN
        for c in comms:
            if c.status == CommunicationStatus.PENDING_APPROVAL.value:
                c.status = CommunicationStatus.DECLINED.value
                c.declined_by_user_id = actor_user_id
                c.declined_at = now
        for inv in invs:
            if inv.status not in (InvestigationStatus.COMPLETED.value, InvestigationStatus.CANCELLED.value):
                inv.status = InvestigationStatus.CANCELLED.value
        for item in (
            await session.execute(
                select(AttentionItem).where(
                    AttentionItem.application_id == job.application_id, AttentionItem.status == "open"
                )
            )
        ).scalars():
            if (item.context or {}).get("kind") == "screening_approval":
                item.status = "resolved"
                item.resolved_at = now
                item.resolved_by = actor_user_id
        job.status = ProcessingJobStatus.COMPLETED.value
        job.completed_at = now
        job.lease_expires_at = None
        session.add(TimelineEvent(
            organization_id=repo.organization_id,
            application_id=job.application_id,
            twin_run_id=None,
            title="Draft Screening Question Withdrawn",
            why=f"{actor_label} {because}. The question had not been approved, so the candidate "
            "was never contacted.",
            event_data={"withdrawn_by_user_id": str(actor_user_id)},
            sort_key=int(now.timestamp()),
            actor="recruiter",
        ))
        released.add(job.application_id)
    await session.flush()
    return released
