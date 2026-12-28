"""Rediscovery: people the workspace already holds, considered for another search (D19).

The model proposes search terms per requirement (one call). Everything after
that is deterministic: a full-text prefilter in PostgreSQL, then a literal
word-boundary match in Python. Every quote shown is a verbatim slice of the
stored resume text and contains one of the proposed terms.

Adding a person creates a NEW application on the target search (the original
application is untouched), held at `sourced` ("Not yet applied", D35 amending
D19): they applied to a different role once, not to this one, so nothing reads
or judges them yet. The next step is an invitation to apply, approved by the
recruiter like every candidate email (D1, D26). When they apply through it,
with the resume on file or a newer one, the SAME application enters the normal
pipeline (`recruiter_ai.sourcing.invitations`). Nothing here contacts a candidate.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import (
    ApplicationStage,
    EligibilityStatus,
    HiringGoalStatus,
    WaitingFor,
)
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact, ResumeDocument
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink, SourcingRun
from recruiter_ai.domain.repositories import ConflictError, DomainError, NotFoundError, TenantRepository
from recruiter_ai.intelligence.fairness import lint_requirement
from recruiter_ai.llm.gateway import LLMGateway
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask

REDISCOVERY_SOURCE = "rediscovery"
INTERNAL_PLATFORM = "internal"
RUN_KIND = "rediscovery"

MAX_ADD = 25  # people per add, so one click cannot exhaust the daily AI limit
MAX_PEOPLE = 50  # people returned by one preview
MAX_REQUIREMENTS = 12
MAX_TERMS = 6
MAX_DOCUMENTS_SCANNED = 1000
QUOTE_BEFORE = 100
QUOTE_AFTER = 140

_IMPORTANCE_ORDER = {"must_have": 0, "preferred": 1, "nice_to_have": 2}

SYSTEM_PROMPT = (
    "You help a recruiter search resumes their company already holds. "
    "For each requirement, propose up to 6 short search terms (1 to 3 words each) that "
    "would appear word for word in the resume of someone who meets it: tools, "
    "technologies, job titles, domain words, concrete activities. Prefer specific terms "
    "(\"on-call\", \"PostgreSQL\") over generic ones (\"experience\", \"skills\"). "
    "Never propose terms about age, gender, ethnicity, religion, nationality, disability, "
    "marital status or any other protected characteristic. "
    "Return each requirement id exactly as given."
)


class ProposedTerms(BaseModel):
    requirement_id: str
    terms: list[str] = Field(default_factory=list)


class SearchTermsResult(BaseModel):
    requirements: list[ProposedTerms] = Field(default_factory=list)


@dataclass
class Match:
    requirement_id: UUID
    requirement_name: str
    importance: str
    term: str
    quote: str


@dataclass
class OtherSearch:
    hiring_goal_id: UUID
    title: str
    lane: str | None


@dataclass
class Person:
    candidate_id: UUID
    name: str | None
    resume_date: datetime
    resume_artifact_id: UUID
    matches: list[Match] = field(default_factory=list)
    other_searches: list[OtherSearch] = field(default_factory=list)


@dataclass
class Preview:
    run_id: UUID
    terms: list[tuple[Requirement, list[str]]]
    people: list[Person]
    unreadable_count: int


@dataclass
class AddOutcome:
    run_id: UUID
    added: list[tuple[UUID, UUID]]  # (candidate_id, application_id)
    skipped: list[tuple[UUID, str]]  # (candidate_id, reason)
    replay: bool = False


# ── Terms ────────────────────────────────────────────────────────────────


def clean_terms(raw: list[str]) -> list[str]:
    """Keep short, distinct terms that do not encode a protected characteristic."""
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        term = " ".join(str(item).replace('"', " ").split())
        if not 2 <= len(term) <= 40 or len(term.split()) > 3:
            continue
        if not any(ch.isalnum() for ch in term) or lint_requirement(term):
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(term)
        if len(out) == MAX_TERMS:
            break
    return out


async def propose_terms(llm: LLMGateway, requirements: list[Requirement]) -> dict[UUID, list[str]]:
    """One model call. Unknown requirement ids in the reply are ignored."""
    payload = [{"id": str(r.id), "name": r.name, "description": r.description} for r in requirements]
    result = await llm.complete_structured(
        task=LLMTask.PROPOSE_SEARCH_TERMS,
        messages=[
            EnvelopeMessage(trust=ContentTrust.SYSTEM, text=SYSTEM_PROMPT),
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=json.dumps({"requirements": payload})),
        ],
        response_model=SearchTermsResult,
    )
    known = {str(r.id): r.id for r in requirements}
    terms: dict[UUID, list[str]] = {}
    output = result.output
    assert isinstance(output, SearchTermsResult)
    for item in output.requirements:
        rid = known.get(item.requirement_id)
        if rid is not None:
            terms[rid] = clean_terms(item.terms)
    return terms


# ── Matching (deterministic) ─────────────────────────────────────────────


def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)


def find_quote(text: str, terms: list[str]) -> tuple[str, str] | None:
    """Earliest occurrence of any term, as (term, verbatim quote around it)."""
    best: tuple[int, int, str] | None = None
    for term in terms:
        m = _term_pattern(term).search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), m.end(), term)
    if best is None:
        return None
    start, end, term = best
    lo = max(0, start - QUOTE_BEFORE)
    hi = min(len(text), end + QUOTE_AFTER)
    quote = " ".join(text[lo:hi].split())
    return term, ("…" if lo > 0 else "") + quote + ("…" if hi < len(text) else "")


def _ordered_requirements(requirements: list[Requirement]) -> list[Requirement]:
    return sorted(requirements, key=lambda r: _IMPORTANCE_ORDER.get(r.importance, 3))[:MAX_REQUIREMENTS]


def _tsquery_text(terms: list[str]) -> str:
    return " or ".join(f'"{t}"' for t in terms)


# ── Preview ──────────────────────────────────────────────────────────────


async def _require_published_goal(repo: TenantRepository, hiring_goal_id: UUID) -> HiringGoal:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if goal.status != HiringGoalStatus.PUBLISHED.value:
        raise DomainError(
            "goal_not_published",
            "Confirm the hiring requirements and publish the search before adding people to it.",
            409,
        )
    return goal


async def preview(
    session: AsyncSession, repo: TenantRepository, llm: LLMGateway, *, hiring_goal_id: UUID, user_id: UUID
) -> Preview:
    goal = await _require_published_goal(repo, hiring_goal_id)
    org_id = repo.organization_id
    requirements = _ordered_requirements(list(await repo.current_requirements(goal)))
    terms_by_req = await propose_terms(llm, requirements) if requirements else {}
    searchable = [(r, terms_by_req.get(r.id, [])) for r in requirements]
    all_terms = list(dict.fromkeys(t for _, ts in searchable for t in ts))

    on_this_search = select(CandidateApplication.candidate_id).where(
        CandidateApplication.organization_id == org_id,
        CandidateApplication.hiring_goal_id == goal.id,
    )
    newest_doc = (
        select(ResumeDocument)
        .join(Candidate, Candidate.id == ResumeDocument.candidate_id)
        .where(
            ResumeDocument.organization_id == org_id,
            Candidate.organization_id == org_id,
            Candidate.pii_cleared_at.is_(None),
            ResumeDocument.candidate_id.not_in(on_this_search),
        )
        .order_by(ResumeDocument.candidate_id, ResumeDocument.created_at.desc())
        .distinct(ResumeDocument.candidate_id)
        .subquery()
    )

    people: list[Person] = []
    if all_terms:
        tsquery = func.websearch_to_tsquery("english", _tsquery_text(all_terms))
        tsvector = func.to_tsvector("english", newest_doc.c.text)
        rows = (
            await session.execute(
                select(newest_doc, Candidate.name)
                .join(Candidate, Candidate.id == newest_doc.c.candidate_id)
                .where(tsvector.op("@@")(tsquery))
                .order_by(func.ts_rank(tsvector, tsquery).desc())
                .limit(MAX_DOCUMENTS_SCANNED)
            )
        ).all()
        for row in rows:
            person = Person(
                candidate_id=row.candidate_id,
                name=row.name,
                resume_date=row.created_at,
                resume_artifact_id=row.resume_artifact_id,
            )
            for req, terms in searchable:
                found = find_quote(row.text, terms) if terms else None
                if found:
                    person.matches.append(Match(req.id, req.name, req.importance, found[0], found[1]))
            if person.matches:
                people.append(person)

    people.sort(
        key=lambda p: (
            -sum(1 for m in p.matches if m.importance == "must_have"),
            -len(p.matches),
            -p.resume_date.timestamp(),
        )
    )
    people = people[:MAX_PEOPLE]
    await _attach_other_searches(session, org_id, people)

    has_document = select(ResumeDocument.candidate_id).where(ResumeDocument.organization_id == org_id)
    unreadable_count = (
        await session.execute(
            select(func.count())
            .select_from(Candidate)
            .where(
                Candidate.organization_id == org_id,
                Candidate.pii_cleared_at.is_(None),
                Candidate.id.not_in(on_this_search),
                Candidate.id.not_in(has_document),
            )
        )
    ).scalar_one()

    run = SourcingRun(
        organization_id=org_id,
        hiring_goal_id=goal.id,
        created_by=user_id,
        status="draft",
        sources=[INTERNAL_PLATFORM],
        target_count=MAX_ADD,
        plan_snapshot={
            "kind": RUN_KIND,
            "terms": {str(r.id): ts for r, ts in searchable},
            "shown": {str(p.candidate_id): str(p.resume_artifact_id) for p in people},
        },
        queries={},
    )
    session.add(run)
    await session.flush()
    return Preview(run_id=run.id, terms=searchable, people=people, unreadable_count=int(unreadable_count))


async def _attach_other_searches(session: AsyncSession, org_id: UUID, people: list[Person]) -> None:
    if not people:
        return
    by_id = {p.candidate_id: p for p in people}
    rows = await session.execute(
        select(CandidateApplication.candidate_id, HiringGoal.id, HiringGoal.title, CandidateApplication.current_lane)
        .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
        .where(
            CandidateApplication.organization_id == org_id,
            CandidateApplication.candidate_id.in_(list(by_id)),
        )
        .order_by(CandidateApplication.created_at.desc())
    )
    for candidate_id, goal_id, title, lane in rows:
        by_id[candidate_id].other_searches.append(OtherSearch(goal_id, title, lane))


# ── Add ──────────────────────────────────────────────────────────────────


async def add(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
    run_id: UUID,
    candidate_ids: list[UUID],
) -> AddOutcome:
    org_id = repo.organization_id
    ids = list(dict.fromkeys(candidate_ids))
    if not 1 <= len(ids) <= MAX_ADD:
        raise DomainError("invalid_selection", f"Choose between 1 and {MAX_ADD} people.", 422)

    run = (
        await session.execute(
            select(SourcingRun)
            .where(
                SourcingRun.id == run_id,
                SourcingRun.organization_id == org_id,
                SourcingRun.hiring_goal_id == hiring_goal_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    snapshot = dict(run.plan_snapshot or {}) if run else {}
    if run is None or snapshot.get("kind") != RUN_KIND:
        raise NotFoundError("Rediscovery preview not found")

    if run.status == "completed":
        # Replay: report what this preview already added; never add twice.
        links = (
            await session.execute(
                select(SourcingCandidateLink).where(
                    SourcingCandidateLink.organization_id == org_id,
                    SourcingCandidateLink.sourcing_run_id == run.id,
                )
            )
        ).scalars().all()
        return AddOutcome(run.id, [(link.candidate_id, link.application_id) for link in links], [], replay=True)
    if run.status != "draft":
        raise ConflictError(f"This preview is {run.status}.")

    goal = await _require_published_goal(repo, hiring_goal_id)
    shown = cast(dict[str, str], snapshot.get("shown") or {})
    if any(str(cid) not in shown for cid in ids):
        raise DomainError("invalid_selection", "Only people shown in this preview can be added.", 422)

    now = datetime.now(UTC)
    added: list[tuple[UUID, UUID]] = []
    skipped: list[tuple[UUID, str]] = []
    for candidate_id in ids:
        candidate = await repo.get_candidate(candidate_id)
        if candidate is None or candidate.pii_cleared_at is not None:
            skipped.append((candidate_id, "not_available"))
            continue
        if await repo.get_application_for_goal(candidate_id, goal.id) is not None:
            skipped.append((candidate_id, "already_on_search"))
            continue
        source = (
            await session.execute(
                select(ResumeArtifact).where(
                    ResumeArtifact.id == UUID(shown[str(candidate_id)]),
                    ResumeArtifact.organization_id == org_id,
                    ResumeArtifact.candidate_id == candidate_id,
                )
            )
        ).scalar_one_or_none()
        if source is None:
            skipped.append((candidate_id, "no_resume"))
            continue

        # Held until they apply: no resume copy and no processing job yet. The
        # preview's `shown` map records which resume they may apply with.
        application = CandidateApplication(
            organization_id=org_id,
            candidate_id=candidate_id,
            hiring_goal_id=goal.id,
            source=REDISCOVERY_SOURCE,
            stage=ApplicationStage.SOURCED.value,
            eligibility_status=EligibilityStatus.PENDING.value,
            waiting_for=WaitingFor.NONE.value,
            created_at=now,
            updated_at=now,
        )
        session.add(application)
        await session.flush()
        session.add(
            SourcingCandidateLink(
                organization_id=org_id,
                sourcing_run_id=run.id,
                candidate_id=candidate_id,
                application_id=application.id,
                source_platform=INTERNAL_PLATFORM,
                created_at=now,
            )
        )
        await session.flush()
        added.append((candidate_id, application.id))

    run.status = "completed"
    run.completed_at = now
    run.updated_at = now
    run.imported_count = len(added)
    return AddOutcome(run.id, added, skipped)
