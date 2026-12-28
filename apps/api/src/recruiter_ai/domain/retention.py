"""How long people who weren't hired are kept. Off until an admin chooses.

A person goes when nothing is open for them any more (every role closed, or the
recruiter's answer was no, or they left) and nothing has happened for the chosen
time. Anyone hired, or still in play anywhere, stays. It is the same erasure as
a request from the person (domain/erasure.py)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import CandidateMessage, Interview
from recruiter_ai.domain.models.organization import Organization

logger = logging.getLogger(__name__)

MIN_MONTHS, MAX_MONTHS = 3, 60
A_NIGHT = 200
_OVER = ("recruiter_reject", "recruiter_offer_declined", "recruiter_withdrew")


def _aware(v: datetime | None) -> datetime | None:
    return v if v is None or v.tzinfo else v.replace(tzinfo=UTC)


async def due(session, organization_id: UUID, months: int, now: datetime | None = None) -> list[UUID]:
    before = (now or datetime.now(UTC)) - timedelta(days=round(months * 30.44))
    people: dict[UUID, bool] = {}
    for cid, created, updated, app, decision, status, closed_at in (await session.execute(
        select(Candidate.id, Candidate.created_at, Candidate.updated_at, CandidateApplication, Decision, HiringGoal.status, HiringGoal.closed_at)
        .join(CandidateApplication, CandidateApplication.candidate_id == Candidate.id)
        .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
        .outerjoin(Decision, Decision.id == CandidateApplication.current_decision_id)
        .where(Candidate.organization_id == organization_id, Candidate.pii_cleared_at.is_(None), Candidate.created_at < before))).all():
        action = decision.next_action if decision else None
        over = (action in _OVER or status in ("closed", "achieved")) and action != "recruiter_hired"
        last = max(x for x in map(_aware, (created, updated, app.created_at, app.updated_at,
                                           decision.created_at if decision else None, closed_at)) if x)
        people[cid] = people.get(cid, True) and over and last < before
    ids = [cid for cid, gone in people.items() if gone]
    if not ids:
        return []
    for model in (CandidateMessage, Interview):  # a later word with them, or a meeting
        busy = set((await session.execute(
            select(CandidateApplication.candidate_id).join(model, model.application_id == CandidateApplication.id)
            .where(CandidateApplication.candidate_id.in_(ids)).group_by(CandidateApplication.candidate_id)
            .having(func.max(model.updated_at) >= before))).scalars())
        ids = [i for i in ids if i not in busy]
    return ids


async def run(ctx: dict[str, Any], now: datetime | None = None) -> None:
    from recruiter_ai.domain.erasure import erase_candidate
    from recruiter_ai.infra.storage import delete_file

    async with ctx["session_factory"]() as session:
        chosen = [(o.id, o.retention_months, o.retention_set_by) for o in (await session.execute(select(Organization).where(
            Organization.retention_months.is_not(None), Organization.retention_set_by.is_not(None),
            Organization.suspended_at.is_(None)))).scalars()]
    for organization_id, months, admin_id in chosen:
        async with ctx["session_factory"]() as session:
            ids = (await due(session, organization_id, months, now))[:A_NIGHT]
        for candidate_id in ids:  # one at a time: a failure stops one person, not the night
            try:
                async with ctx["session_factory"]() as session:
                    await erase_candidate(session, organization_id=organization_id, candidate_id=candidate_id,
                                          actor_user_id=admin_id, delete_file=delete_file)
                    await session.commit()
            except Exception:
                logger.exception("retention_erasure_failed candidate=%s", candidate_id)
        if ids:
            logger.info("retention.run organization=%s months=%s erased=%s", organization_id, months, len(ids))
