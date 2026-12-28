from __future__ import annotations

from collections.abc import Sequence
from typing import Any, TypeVar
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase

from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import (
    CandidateEvaluation,
    CandidateEvidence,
    Decision,
    RequirementJudgment,
    ResumeArtifact,
)
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.models.ideal_candidates import IdealCandidate, CandidateCharacteristic
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.models.recruiter_profile import RecruiterProfile
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink, SourcingRun
from recruiter_ai.domain.models.twin_run import TimelineEvent, TwinRun
from recruiter_ai.domain.models.user import Membership, User

T = TypeVar("T", bound=DeclarativeBase)


class DomainError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class NotFoundError(DomainError):
    def __init__(self, message: str = "Not found") -> None:
        super().__init__("not_found", message, 404)


class ConflictError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("conflict", message, 409)


class ForbiddenError(DomainError):
    def __init__(self, message: str = "Forbidden") -> None:
        super().__init__("forbidden", message, 403)


class TenantRepository:
    """Every tenant query is filtered by organization_id in this layer, not in handlers."""

    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    def scoped(self, stmt: Select[Any], column: Any) -> Select[Any]:
        return stmt.where(column == self.organization_id)

    async def organization(self) -> Organization:
        row = await self.session.get(Organization, self.organization_id)
        if row is None:
            raise NotFoundError("Organization not found")
        return row

    async def membership_for(self, user_id: UUID) -> Membership | None:
        result = await self.session.execute(
            select(Membership).where(
                Membership.organization_id == self.organization_id,
                Membership.user_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    async def recruiter_profile(self, user_id: UUID) -> RecruiterProfile | None:
        result = await self.session.execute(
            select(RecruiterProfile).where(
                RecruiterProfile.organization_id == self.organization_id,
                RecruiterProfile.user_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_hiring_goal(self, hiring_goal_id: UUID) -> HiringGoal | None:
        result = await self.session.execute(
            self.scoped(select(HiringGoal).where(HiringGoal.id == hiring_goal_id), HiringGoal.organization_id)
        )
        return result.scalar_one_or_none()

    async def list_hiring_goal_messages(self, hiring_goal_id: UUID) -> Sequence[Any]:
        from recruiter_ai.domain.models.hiring import HiringGoalMessage
        result = await self.session.execute(
            self.scoped(
                select(HiringGoalMessage)
                .where(HiringGoalMessage.hiring_goal_id == hiring_goal_id)
                .order_by(HiringGoalMessage.created_at.asc()),
                HiringGoalMessage.organization_id,
            )
        )
        return result.scalars().all()

    async def list_hiring_goals(self) -> Sequence[HiringGoal]:
        result = await self.session.execute(
            self.scoped(select(HiringGoal).order_by(HiringGoal.created_at.desc()), HiringGoal.organization_id)
        )
        return result.scalars().all()

    async def get_role_for_goal(self, hiring_goal_id: UUID) -> Role | None:
        result = await self.session.execute(
            self.scoped(
                select(Role).where(Role.hiring_goal_id == hiring_goal_id),
                Role.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def current_requirements(self, goal: HiringGoal) -> Sequence[Requirement]:
        result = await self.session.execute(
            self.scoped(
                select(Requirement)
                .where(
                    Requirement.hiring_goal_id == goal.id,
                    Requirement.version == goal.requirements_version,
                )
                .order_by(Requirement.created_at.asc()),
                Requirement.organization_id,
            )
        )
        return result.scalars().all()

    async def requirements_at_version(
        self, hiring_goal_id: UUID, version: int
    ) -> Sequence[Requirement]:
        result = await self.session.execute(
            self.scoped(
                select(Requirement).where(
                    Requirement.hiring_goal_id == hiring_goal_id,
                    Requirement.version == version,
                ).order_by(Requirement.created_at.asc()),
                Requirement.organization_id,
            )
        )
        return result.scalars().all()

    async def get_candidate(self, candidate_id: UUID) -> Candidate | None:
        result = await self.session.execute(
            self.scoped(select(Candidate).where(Candidate.id == candidate_id), Candidate.organization_id)
        )
        return result.scalar_one_or_none()

    async def list_candidates_by_ids(self, candidate_ids: list[UUID]) -> Sequence[Candidate]:
        if not candidate_ids:
            return []
        result = await self.session.execute(
            self.scoped(
                select(Candidate).where(Candidate.id.in_(candidate_ids)),
                Candidate.organization_id,
            )
        )
        return result.scalars().all()

    async def get_candidate_by_email_hash(self, email_hash: str) -> Candidate | None:
        result = await self.session.execute(
            self.scoped(
                select(Candidate).where(Candidate.email_hash == email_hash),
                Candidate.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_application(self, application_id: UUID) -> CandidateApplication | None:
        result = await self.session.execute(
            self.scoped(
                select(CandidateApplication).where(CandidateApplication.id == application_id),
                CandidateApplication.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_applications_for_goal(self, hiring_goal_id: UUID) -> Sequence[CandidateApplication]:
        result = await self.session.execute(
            self.scoped(
                select(CandidateApplication)
                .where(CandidateApplication.hiring_goal_id == hiring_goal_id)
                .order_by(CandidateApplication.created_at.desc()),
                CandidateApplication.organization_id,
            )
        )
        return result.scalars().all()

    async def get_application_for_goal(
        self, candidate_id: UUID, hiring_goal_id: UUID
    ) -> CandidateApplication | None:
        result = await self.session.execute(
            self.scoped(
                select(CandidateApplication).where(
                    CandidateApplication.candidate_id == candidate_id,
                    CandidateApplication.hiring_goal_id == hiring_goal_id,
                ),
                CandidateApplication.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_open_attention(self, application_id: UUID) -> Sequence[AttentionItem]:
        result = await self.session.execute(
            self.scoped(
                select(AttentionItem).where(
                    AttentionItem.application_id == application_id,
                    AttentionItem.status == "open",
                ),
                AttentionItem.organization_id,
            )
        )
        return result.scalars().all()

    async def get_resume_artifact(self, application_id: UUID) -> ResumeArtifact | None:
        result = await self.session.execute(
            self.scoped(
                select(ResumeArtifact)
                .where(ResumeArtifact.application_id == application_id)
                .order_by(ResumeArtifact.created_at.desc()),
                ResumeArtifact.organization_id,
            )
        )
        return result.scalars().first()

    async def list_evidence(self, application_id: UUID) -> Sequence[CandidateEvidence]:
        result = await self.session.execute(
            self.scoped(
                select(CandidateEvidence).where(CandidateEvidence.application_id == application_id),
                CandidateEvidence.organization_id,
            )
        )
        return result.scalars().all()

    async def list_evidence_for_requirement(
        self, application_id: UUID, requirement_id: UUID
    ) -> Sequence[CandidateEvidence]:
        result = await self.session.execute(
            self.scoped(
                select(CandidateEvidence)
                .where(
                    CandidateEvidence.application_id == application_id,
                    CandidateEvidence.requirement_id == requirement_id,
                )
                .order_by(CandidateEvidence.created_at.asc()),
                CandidateEvidence.organization_id,
            )
        )
        return result.scalars().all()

    async def list_evidence_by_ids(
        self, application_id: UUID, evidence_ids: list[str]
    ) -> Sequence[CandidateEvidence]:
        if not evidence_ids:
            return []
        result = await self.session.execute(
            self.scoped(
                select(CandidateEvidence).where(
                    CandidateEvidence.application_id == application_id,
                    CandidateEvidence.id.in_([UUID(eid) for eid in evidence_ids]),
                ),
                CandidateEvidence.organization_id,
            )
        )
        return result.scalars().all()

    async def get_latest_evaluation(self, application_id: UUID) -> CandidateEvaluation | None:
        result = await self.session.execute(
            self.scoped(
                select(CandidateEvaluation)
                .where(CandidateEvaluation.application_id == application_id)
                .order_by(CandidateEvaluation.evaluation_version.desc()),
                CandidateEvaluation.organization_id,
            ).limit(1)
        )
        return result.scalar_one_or_none()

    async def get_judgments(self, application_id: UUID, evaluation_id: UUID | None = None) -> Sequence[RequirementJudgment]:
        stmt = select(RequirementJudgment).where(RequirementJudgment.application_id == application_id)
        if evaluation_id is not None:
            stmt = stmt.where(RequirementJudgment.evaluation_id == evaluation_id)
            
        result = await self.session.execute(
            self.scoped(
                stmt.order_by(RequirementJudgment.created_at.desc()),
                RequirementJudgment.organization_id,
            )
        )
        all_j = result.scalars().all()
        seen = set()
        latest = []
        for j in all_j:
            if j.requirement_id not in seen:
                seen.add(j.requirement_id)
                latest.append(j)
        return latest

    async def get_latest_twin_decision(self, application_id: UUID) -> Decision | None:
        """The Twin's latest assessment, ignoring recruiter decisions (G-05)."""
        result = await self.session.execute(
            self.scoped(
                select(Decision)
                .where(Decision.application_id == application_id, Decision.created_by == "twin")
                .order_by(Decision.created_at.desc())
                .limit(1),
                Decision.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_current_decision(self, application_id: UUID) -> Decision | None:
        """The decision that stands now (``current_decision_id``). An undone decision
        stays in the ledger but is never current; use this for what to show."""
        app = await self.get_application(application_id)
        if app is None or app.current_decision_id is None:
            return None
        result = await self.session.execute(
            self.scoped(select(Decision).where(Decision.id == app.current_decision_id), Decision.organization_id)
        )
        return result.scalar_one_or_none()

    async def get_latest_decision(self, application_id: UUID) -> Decision | None:
        result = await self.session.execute(
            self.scoped(
                select(Decision)
                .where(Decision.application_id == application_id)
                .order_by(Decision.created_at.desc())
                .limit(1),
                Decision.organization_id,
            )
        )
        return result.scalar_one_or_none()



    async def list_decisions_by_ids(self, decision_ids: list[UUID]) -> Sequence[Decision]:
        if not decision_ids:
            return []
        result = await self.session.execute(
            self.scoped(select(Decision).where(Decision.id.in_(decision_ids)), Decision.organization_id)
        )
        return result.scalars().all()

    async def get_twin_run(self, run_id: UUID) -> TwinRun | None:
        result = await self.session.execute(
            self.scoped(select(TwinRun).where(TwinRun.id == run_id), TwinRun.organization_id)
        )
        return result.scalar_one_or_none()

    async def list_timeline(self, application_id: UUID) -> Sequence[TimelineEvent]:
        result = await self.session.execute(
            self.scoped(
                select(TimelineEvent)
                .where(TimelineEvent.application_id == application_id)
                .order_by(TimelineEvent.sort_key.asc()),
                TimelineEvent.organization_id,
            )
        )
        return result.scalars().all()

    async def get_public_job_for_goal(self, hiring_goal_id: UUID) -> PublicJob | None:
        result = await self.session.execute(
            self.scoped(
                select(PublicJob).where(PublicJob.hiring_goal_id == hiring_goal_id),
                PublicJob.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_public_job(self, public_job_id: UUID) -> PublicJob | None:
        result = await self.session.execute(
            self.scoped(
                select(PublicJob).where(PublicJob.id == public_job_id),
                PublicJob.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_ideal_candidate(self, hiring_goal_id: UUID) -> IdealCandidate | None:
        result = await self.session.execute(
            self.scoped(
                select(IdealCandidate)
                .where(IdealCandidate.hiring_goal_id == hiring_goal_id)
                .order_by(IdealCandidate.version.desc()),
                IdealCandidate.organization_id
            ).limit(1)
        )
        return result.scalar_one_or_none()

    async def list_candidate_characteristics(self, ideal_candidate_id: UUID) -> Sequence[CandidateCharacteristic]:
        result = await self.session.execute(
            self.scoped(
                select(CandidateCharacteristic).where(
                    CandidateCharacteristic.ideal_candidate_id == ideal_candidate_id
                ).order_by(CandidateCharacteristic.position),
                CandidateCharacteristic.organization_id
            )
        )
        return result.scalars().all()

    async def create_sourcing_run(self, sourcing_run: SourcingRun) -> SourcingRun:
        self.session.add(sourcing_run)
        await self.session.flush()
        return sourcing_run

    async def get_sourcing_run(self, sourcing_run_id: UUID) -> SourcingRun | None:
        result = await self.session.execute(
            self.scoped(
                select(SourcingRun).where(SourcingRun.id == sourcing_run_id),
                SourcingRun.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_sourcing_runs(self, hiring_goal_id: UUID) -> Sequence[SourcingRun]:
        result = await self.session.execute(
            self.scoped(
                select(SourcingRun)
                .where(SourcingRun.hiring_goal_id == hiring_goal_id)
                .order_by(SourcingRun.created_at.desc()),
                SourcingRun.organization_id,
            )
        )
        return result.scalars().all()

    async def create_sourcing_candidate_link(self, link: SourcingCandidateLink) -> SourcingCandidateLink:
        self.session.add(link)
        await self.session.flush()
        return link

    async def get_sourcing_candidate_link_by_app(
        self, application_id: UUID
    ) -> SourcingCandidateLink | None:
        result = await self.session.execute(
            self.scoped(
                select(SourcingCandidateLink).where(
                    SourcingCandidateLink.application_id == application_id
                ),
                SourcingCandidateLink.organization_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_sourcing_candidate_links(
        self, sourcing_run_id: UUID
    ) -> Sequence[SourcingCandidateLink]:
        result = await self.session.execute(
            self.scoped(
                select(SourcingCandidateLink)
                .where(SourcingCandidateLink.sourcing_run_id == sourcing_run_id)
                .order_by(SourcingCandidateLink.created_at.desc()),
                SourcingCandidateLink.organization_id,
            )
        )
        return result.scalars().all()


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def get_user(session: AsyncSession, user_id: UUID) -> User | None:
    return await session.get(User, user_id)

