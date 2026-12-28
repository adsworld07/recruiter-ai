"""B-12: everyone the workspace knows, one row per person, found by name, role
or what their resume says. Paged here, not in the browser. Also how long they
are kept."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import reduce
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import Integer, cast, func, literal_column, null, or_, select

from recruiter_ai.domain import retention
from recruiter_ai.domain.duplicates import ADDRESS, address
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.next_step import load_standings
from recruiter_ai.domain.places import other_name, spellings
from recruiter_ai.domain.repositories import NotFoundError
from recruiter_ai.http.deps import DbDep, PrincipalDep, RepoDep
from recruiter_ai.http.routes.team import AdminDep
from recruiter_ai.intelligence.work_history import says_only_years
from recruiter_ai.sourcing.rediscovery import clean_terms, find_quote

router = APIRouter(prefix="/v1", tags=["people"])
MAX_WORDS = 12
# With fewer than this many exact matches for a description, the near ones follow.
FEW = 5
# One or two letters wrong in a name; shorter words are too easily another name.
SAME_NAME, SHORTEST_NAME = 0.85, 5


def _vector():
    # Written exactly as the index ix_resume_artifacts_text_search, so it is used.
    return func.to_tsvector(literal_column("'english'"), func.coalesce(ResumeArtifact.extracted_text, literal_column("''")))


def _name_words(text: str | None) -> list[str]:
    return re.findall(r"[^\W\d_]+", (text or "").lower())


def _alike(typed: list[str], name: str | None) -> bool:
    """Every word typed is in the name, or nearly: "Nandta" for "Nandita"."""
    words = _name_words(name)
    return all(any(t == w or (min(len(t), len(w)) >= SHORTEST_NAME and SequenceMatcher(None, t, w).ratio() >= SAME_NAME) for w in words)
               for t in typed)


def _line(text: str, phrase: str, words: list[str]) -> str | None:
    """The line to show: the phrase itself, else the most telling word in it. The
    search also matches other forms of a word ("payments" for "payment"), so this does."""
    if found := find_quote(text, [phrase]):
        return found[1]
    for w in sorted(words, key=len, reverse=True):
        stem = w[:-1] if len(w) > 4 and w.lower().endswith("s") else w
        m = re.search(rf"(?<!\w){re.escape(stem)}{r'\w{0,3}' if len(stem) > 3 else ''}(?!\w)", text, re.IGNORECASE)
        if m and (found := find_quote(text, [m.group()])):
            return found[1]
    return None


@router.get("/people")
async def search_people(
    db: DbDep, repo: RepoDep, q: str = Query("", max_length=200), limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)
) -> dict[str, Any]:
    q = " ".join(q.split())
    org = repo.organization_id
    applied = select(CandidateApplication.candidate_id, func.max(CandidateApplication.created_at).label("latest")).where(
        CandidateApplication.organization_id == org).group_by(CandidateApplication.candidate_id).subquery()
    where = [Candidate.organization_id == org, Candidate.pii_cleared_at.is_(None)]
    # Bangalore and Bengaluru are one place, whichever the resume says.
    query = reduce(lambda a, b: a.op("||")(b), [func.websearch_to_tsquery("english", t) for t in spellings(q)])
    if q:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
        anything = or_(
            Candidate.name.ilike(like), Candidate.email.ilike(like),
            Candidate.id.in_(select(CandidateApplication.candidate_id).join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
                             .where(CandidateApplication.organization_id == org, HiringGoal.title.ilike(like))),
            Candidate.id.in_(select(ResumeArtifact.candidate_id).where(ResumeArtifact.organization_id == org, _vector().op("@@")(query))))
    everyone = select(Candidate, applied.c.latest).join(applied, applied.c.candidate_id == Candidate.id).where(*where)
    base, order = everyone.where(anything) if q else everyone, [applied.c.latest.desc(), Candidate.id]
    words = [w for w in dict.fromkeys(re.findall(r"[\w.+#-]+", q)) if len(w) > 1]

    async def count(stmt) -> int:
        return (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()

    def some_of() -> Any:
        """Each person, and how many of the words their resumes have."""
        hits = [cast(func.coalesce(func.bool_or(or_(*(_vector().op("@@")(func.plainto_tsquery("english", t)) for t in spellings(w)))), False), Integer)
                for w in words[:MAX_WORDS]]
        return select(ResumeArtifact.candidate_id, sum(hits).label("hits")).where(
            ResumeArtifact.organization_id == org).group_by(ResumeArtifact.candidate_id).subquery()

    total, partial, similar = await count(base), False, False
    exact: set[UUID] | None = None
    if 0 < total < FEW and len(words) > 2 and '"' not in q:
        # Only a resume that pasted every word in has them all; whoever lacks one of
        # them comes after. "in" and "the" are on every resume, so they don't count.
        telling = (await db.execute(select(sum(cast(func.numnode(func.plainto_tsquery("english", w)) > 0, Integer) for w in words[:MAX_WORDS])))).scalar_one()
        if telling > 2:
            exact = set((await db.execute(select(base.subquery().c.id))).scalars())
            near = some_of()
            base = everyone.outerjoin(near, near.c.candidate_id == Candidate.id).where(or_(Candidate.id.in_(exact), near.c.hits >= telling - 1))
            order = [Candidate.id.in_(exact).desc(), *order]
            total = await count(base)
    if not total and (typed := _name_words(q)) and len(typed) <= 4:
        names = (await db.execute(select(Candidate.id, Candidate.name).where(*where))).all()
        if close := [cid for cid, name in names if _alike(typed, name)]:
            base = everyone.where(Candidate.id.in_(close))
            total, similar = await count(base), True
    if not total and 1 < len(words):
        # Nobody has all of it: whoever's resume has some of the words, most first.
        near = some_of()
        base, order = everyone.join(near, near.c.candidate_id == Candidate.id).where(near.c.hits > 0), [near.c.hits.desc(), *order]
        total = await count(base)
        partial = total > 0
    rows = (await db.execute(base.order_by(*order).limit(limit).offset(offset))).all()
    ids = [c.id for c, _ in rows]
    apps = (await db.execute(
        select(CandidateApplication, HiringGoal.title, HiringGoal.status).join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
        .where(CandidateApplication.organization_id == org, CandidateApplication.candidate_id.in_(ids))
        .order_by(CandidateApplication.created_at.desc()))).all()
    standings = await load_standings(repo, [a for a, _, _ in apps])
    roles: dict[UUID, list[dict[str, Any]]] = {}
    for a, title, status in apps:
        step = standings[a.id].step
        roles.setdefault(a.candidate_id, []).append({
            "application_id": str(a.id), "hiring_goal_id": str(a.hiring_goal_id), "title": title, "role_status": status,
            "phase": step.phase_label, "at": a.created_at.isoformat()})
    files: dict[UUID, str | None] = {}
    quotes: dict[UUID, str] = {}
    for cid, text, name in (await db.execute(
        select(ResumeArtifact.candidate_id, ResumeArtifact.extracted_text if q else null(), ResumeArtifact.file_name)
        .where(ResumeArtifact.organization_id == org, ResumeArtifact.candidate_id.in_(ids)).order_by(ResumeArtifact.created_at.desc()))).all():
        files.setdefault(cid, name)
        if q and text and cid not in quotes and (line := _line(text, q.strip('"'), [*words, *(o for w in words if (o := other_name(w)))])):
            quotes[cid] = line
    addresses = {c.id: address(c.email) for c, _ in rows}
    twice = set((await db.execute(select(ADDRESS).where(
        Candidate.organization_id == org, Candidate.pii_cleared_at.is_(None), ADDRESS.in_({a for a in addresses.values() if a}))
        .group_by(ADDRESS).having(func.count() > 1))).scalars())
    return {"total": total, "partial": partial, "similar": similar, "people": [{
        "candidate_id": str(c.id), "name": c.name, "email": c.email, "resume_filename": files.get(c.id),
        "roles": roles.get(c.id, []), "quote": quotes.get(c.id), "near": exact is not None and c.id not in exact,
        # The same address is on another entry: probably one person.
        "also_listed": addresses[c.id] in twice} for c, _ in rows]}


@router.get("/hiring-goals/{hiring_goal_id}/known-people")
async def known_people(hiring_goal_id: UUID, db: DbDep, repo: RepoDep) -> dict[str, int]:
    """How many people from other roles mention at least half of this role's
    must-haves by name. A nudge towards "People you know", which reads properly."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    # "Experience" is on every resume: a must-have named only that says nothing about who may fit.
    terms = clean_terms([r.name for r in await repo.current_requirements(goal) if r.importance == "must_have" and not says_only_years(r.name)])
    if not terms:
        return {"count": 0}
    here = select(CandidateApplication.candidate_id).where(CandidateApplication.hiring_goal_id == goal.id)
    hits = [func.bool_or(_vector().op("@@")(func.phraseto_tsquery("english", t))) for t in terms]
    stmt = (select(ResumeArtifact.candidate_id).join(Candidate, Candidate.id == ResumeArtifact.candidate_id)
            .where(ResumeArtifact.organization_id == repo.organization_id, Candidate.pii_cleared_at.is_(None),
                   ResumeArtifact.candidate_id.not_in(here))
            .group_by(ResumeArtifact.candidate_id)
            .having(sum(cast(h, Integer) for h in hits) * 2 >= len(terms)))
    return {"count": (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()}


class RetentionIn(BaseModel):
    months: int | None = Field(default=None, ge=retention.MIN_MONTHS, le=retention.MAX_MONTHS)


@router.get("/settings/retention")
async def get_retention(db: DbDep, principal: PrincipalDep) -> dict[str, Any]:
    return {"months": (await db.get(Organization, principal.organization_id)).retention_months}


@router.get("/settings/retention/preview")
async def preview_retention(db: DbDep, admin: AdminDep, months: int = Query(ge=retention.MIN_MONTHS, le=retention.MAX_MONTHS)) -> dict[str, int]:
    """How many people tonight's run would erase with this setting."""
    return {"people": len(await retention.due(db, admin.organization_id, months))}


@router.put("/settings/retention")
async def put_retention(payload: RetentionIn, db: DbDep, admin: AdminDep) -> dict[str, Any]:
    org = await db.get(Organization, admin.organization_id)
    org.retention_months, org.retention_set_by = payload.months, admin.user_id if payload.months else None
    await db.flush()
    return {"months": org.retention_months}
