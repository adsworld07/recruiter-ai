"""Phase 3 reliability: a sent screening question without a reply for 5 days
becomes a recruiter item (once). The candidate is not contacted."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.investigation import InvestigationCommunication, ScreeningSession
from recruiter_ai.domain.recovery import SCREENING_REPLY_WINDOW, flag_unanswered_screenings

from tests.test_screening_approval import _seed


async def _mark_sent(session_factory, s, *, days_ago: float, session_status: str = "waiting") -> None:
    async with session_factory() as session:
        comm = await session.get(InvestigationCommunication, s["comm_id"])
        comm.status = "sent"
        comm.sent_at = datetime.now(UTC) - timedelta(days=days_ago)
        (await session.get(ScreeningSession, s["session_id"])).status = session_status
        await session.commit()


async def _items(session_factory, app_id):
    async with session_factory() as session:
        return (await session.execute(
            select(AttentionItem).where(AttentionItem.application_id == app_id, AttentionItem.reason == "screening_unanswered")
        )).scalars().all()


async def test_unanswered_question_is_flagged_once(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Unanswered Org")
    await _mark_sent(session_factory, s, days_ago=SCREENING_REPLY_WINDOW.days + 1)
    assert await flag_unanswered_screenings(session_factory) == [s["comm_id"]]
    assert await flag_unanswered_screenings(session_factory) == []  # no duplicates
    [item] = await _items(session_factory, s["app_id"])
    assert item.status == "open" and item.context["title"] == "Candidate has not replied"
    async with session_factory() as session:
        assert (await session.get(CandidateApplication, s["app_id"])).waiting_for == "recruiter"


async def test_recent_or_answered_questions_are_not_flagged(client, session_factory) -> None:
    recent = await _seed(client, session_factory, org="Recent Org")
    await _mark_sent(session_factory, recent, days_ago=1)
    answered = await _seed(client, session_factory, org="Answered Org")
    await _mark_sent(session_factory, answered, days_ago=10, session_status="active")
    assert await flag_unanswered_screenings(session_factory) == []
    assert await _items(session_factory, recent["app_id"]) == []
    assert await _items(session_factory, answered["app_id"]) == []
