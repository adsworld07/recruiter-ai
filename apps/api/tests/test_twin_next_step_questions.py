"""F-21: the Twin answers "what should I do next?" and "who is waiting on
feedback?" from the same rule as Home and the role page (B-01)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from tests.test_auto_feedback import held
from tests.test_candidate_journey import seed
from tests.test_next_steps_api import decide, twin_says
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room import journey


@pytest.mark.parametrize("asked, kind", [
    ("What should I do next?", "next"),
    ("what's next", "next"),
    ("What needs me today?", "next"),
    ("who needs a decision from me?", "next"),
    ("What are my next steps?", "next"),
    ("What should I do about Asha?", "next"),
    ("Who is waiting on feedback?", "waiting_feedback"),
    ("whose feedback is still missing?", "waiting_feedback"),
    ("Which interviewers haven't given feedback?", "waiting_feedback"),
    ("Who are we waiting on?", "waiting"),
    ("What am I waiting for?", "waiting"),
    ("Who is waiting on me?", "next"),
    # Already answered by something else.
    ("Who is ready for a decision?", "ready"),
    ("Who is waiting for interview confirmation?", "awaiting_confirmation"),
    ("Summarise the feedback from Dev", "feedback_summary"),
])
def test_ordinary_questions_are_recognised(asked, kind) -> None:
    q = journey.match(asked)
    assert q is not None and q.kind == kind


@pytest.mark.parametrize("asked", ["What should I ask in the next interview?", "Who has worked on Next.js?", "Who are the strongest candidates?"])
def test_other_questions_are_left_alone(asked) -> None:
    q = journey.match(asked)
    assert q is None or q.kind not in ("next", "waiting_feedback")


async def ask(session_factory, s, question: str) -> str:
    async with session_factory() as ss:
        repo = TenantRepository(ss, UUID(s["org_id"]))
        goal = await repo.get_hiring_goal(UUID(s["goal_id"]))
        return "\n".join(b.content for b in await journey.answer(repo, goal, journey.match(question), []))


async def test_the_twin_says_the_same_as_home(client, session_factory) -> None:
    s = await seed(client, session_factory, "tn1")
    await twin_says(session_factory, s, s["app_id"], "1")
    said = await ask(session_factory, s, "What should I do next?")
    [home] = (await client.get("/v1/next-steps")).json()["people"]
    assert "Asha Testcase" in said and home["next_step"]["label"] in said

    await decide(client, s["app_id"], "reject")
    assert "Nothing needs you" in await ask(session_factory, s, "What should I do next?")


async def test_who_owes_feedback(client, session_factory) -> None:
    s = await seed(client, session_factory, "tn2")
    assert "No one" in await ask(session_factory, s, "Who is waiting on feedback?")
    await held(client, session_factory, s, ended=datetime.now(UTC) - timedelta(minutes=5))
    said = await ask(session_factory, s, "Who is waiting on feedback?")
    assert "Asha Testcase" in said and "Dev Interviewer" in said


async def test_waiting_on_others_is_not_the_recruiters_own_list(client, session_factory) -> None:
    s = await seed(client, session_factory, "tn3")
    await twin_says(session_factory, s, s["app_id"], "1")
    said = await ask(session_factory, s, "Who are we waiting on?")
    assert "isn't waiting on anyone else" in said and "Meets every must-have" not in said and "1 person needs you" in said
    await held(client, session_factory, s, ended=datetime.now(UTC) - timedelta(minutes=5))
    assert "Dev Interviewer" in await ask(session_factory, s, "Who are we waiting on?")
