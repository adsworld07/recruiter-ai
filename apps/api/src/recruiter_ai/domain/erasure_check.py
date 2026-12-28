"""Every night: do we still hold anything about someone we erased? (CTO review F1)

`erasure_guard` stops a running read from writing about an erased person. This
is the check that it, and everything written after it, really does. It looks at
the same columns the erasure clears. Anything found is erased again and logged
as an error naming the row and the columns, never what was in them.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select

from recruiter_ai.domain.erasure import _OPEN_JOB_STATES, BY_APPLICATION, BY_CANDIDATE, IDENTITY, erase_candidate
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob

logger = logging.getLogger(__name__)


def _holds(model: Any, column: str, blank: Any):
    c = getattr(model, column)
    return c.is_not(None) if blank is None else and_(c.is_not(None), c.is_distinct_from(blank))


async def leftovers(session) -> dict[UUID, set[str]]:
    """Erased people who still have something: {candidate id: {table.column}}."""
    found: dict[UUID, set[str]] = defaultdict(set)

    async def look(model: Any, conditions: dict[str, Any], join=None) -> None:
        stmt = select(Candidate.id, *[c.label(k) for k, c in conditions.items()]).select_from(Candidate)
        if join is not None:
            stmt = join(stmt)
        rows = await session.execute(stmt.where(Candidate.pii_cleared_at.is_not(None), or_(*conditions.values())))
        for candidate_id, *flags in rows:
            found[candidate_id] |= {f"{model.__tablename__}.{k}" for k, held in zip(conditions, flags, strict=True) if held}

    await look(Candidate, {c: _holds(Candidate, c, blank) for c, blank in IDENTITY.items()})
    for model, blanks in BY_CANDIDATE.values():
        await look(model, {c: _holds(model, c, b) for c, b in blanks.items()},
                   lambda s, m=model: s.join(m, m.candidate_id == Candidate.id))

    def by_application(s, m):
        return s.join(CandidateApplication, CandidateApplication.candidate_id == Candidate.id).join(
            m, m.application_id == CandidateApplication.id)

    for model, blanks in BY_APPLICATION.values():
        await look(model, {c: _holds(model, c, b) for c, b in blanks.items()}, lambda s, m=model: by_application(s, m))
    await look(CandidateProcessingJob, {"status": CandidateProcessingJob.status.in_(_OPEN_JOB_STATES)},
               lambda s: by_application(s, CandidateProcessingJob))
    return dict(found)


async def check_erased_people(ctx: dict[str, Any]) -> dict[str, int]:
    from sqlalchemy import func

    from recruiter_ai.infra.storage import delete_file

    session_factory = ctx["session_factory"]
    async with session_factory() as session:
        checked = (await session.execute(
            select(func.count()).select_from(Candidate).where(Candidate.pii_cleared_at.is_not(None)))).scalar_one()
        held = await leftovers(session)
        owner = dict((await session.execute(
            select(Candidate.id, Candidate.organization_id).where(Candidate.id.in_(held)))).tuples().all()) if held else {}
    cleared = 0
    for candidate_id, columns in held.items():
        logger.error("erased_person_held_data candidate_id=%s organization_id=%s columns=%s",
                     candidate_id, owner[candidate_id], ",".join(sorted(columns)))
        try:
            async with session_factory() as session:
                await erase_candidate(session, organization_id=owner[candidate_id], candidate_id=candidate_id,
                                      actor_user_id=None, delete_file=delete_file)
                await session.commit()
            cleared += 1
        except Exception:
            logger.exception("erased_person_clearing_failed candidate_id=%s", candidate_id)
    logger.info("erasure_check.run people_checked=%s held_data=%s cleared=%s", checked, len(held), cleared)
    return {"people_checked": checked, "held_data": len(held), "cleared": cleared}
