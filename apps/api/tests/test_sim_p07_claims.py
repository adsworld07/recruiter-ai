"""Recruiter simulation, problem 7: "Single-handedly architected the entire payments ecosystem" counted
as payments experience "Shown". A boast with nothing behind it is now "claimed, no detail"; it asks
for more and never counts against anyone."""

from __future__ import annotations

from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from tests.test_candidate_journey import seed
from tests.test_candidate_story import quoted, story
from recruiter_ai.intelligence.judgment_contracts import CLAIMED, enforce_claim_contract, is_boast

PAYMENTS = "Payments domain experience"


@pytest.mark.parametrize("quote, name", [
    ("Single-handedly architected the entire payments ecosystem", PAYMENTS),
    ("Single-handedly architected the entire payments ecosystem at PayCo", PAYMENTS),
    ("World-class payments visionary", PAYMENTS),
    ("Python guru and 10x engineer", "Python"),
    ("World-class expert in Python.", "Python"),  # most resume lines end in a full stop
    ("Revolutionised backend engineering with best-in-class solutions", "Backend engineering"),
    # Simulation 2026-12-20: both counted as "Shown" for payments, while the first was "Claimed" for Java.
    ("World-class expert in Java and every payment technology.", "Payment systems"),
    ("Architected everything for the payments business.", "Payment systems"),
])
def test_a_boast_with_nothing_behind_it(quote, name) -> None:
    assert is_boast(quote, name)


@pytest.mark.parametrize("quote, name", [
    ("Built UPI and card payment flows handling 2 million transactions a day", PAYMENTS),
    ("Single-handedly built the refund service, cutting failures by 30%", PAYMENTS),  # a boast with detail
    ("Single-handedly moved card payments to Kafka", PAYMENTS),
    ("Rewrote the entire test suite", "Testing"),
    ("Owned the payments backend", PAYMENTS),
    ("Expert in Python, Django and FastAPI", "Python"),
    ("World-class services in Python on Node.js.", "Python"),
    ("Worked on the payments team", PAYMENTS),
])
def test_ordinary_work_is_not_a_boast(quote, name) -> None:
    assert not is_boast(quote, name)


def contract(quotes: list[str], *, state="supported", source="resume"):
    req = NS(id=uuid4(), name=PAYMENTS, type="experience", description="")
    rows = [NS(id=uuid4(), verified=True, verbatim_text=q, source_locator={"start": i}, source_type=source) for i, q in enumerate(quotes)]
    return enforce_claim_contract(req, state, "Shows payments work.", [], rows, [r.id for r in rows], "EXPERIENCE\n" + "\n".join(quotes))


def test_only_boasts_is_claimed_not_shown() -> None:
    state, reason, unknowns = contract(["Single-handedly architected the entire payments ecosystem"])
    assert state == "partially_supported" and reason.startswith(CLAIMED) and "Single-handedly" in reason and unknowns


def test_real_work_beside_a_boast_still_counts() -> None:
    assert contract(["World-class payments visionary", "Built card payment flows in Python"])[0] == "supported"


@pytest.mark.parametrize("state", ["unknown", "partially_supported", "contradicted"])
def test_a_boast_never_lowers_anything_else(state) -> None:
    assert contract(["World-class payments visionary"], state=state)[0] == state


async def test_the_recruiter_reads_claimed_no_detail(client, session_factory) -> None:
    from sqlalchemy import update

    from tests.test_interviewer_link import judged
    from recruiter_ai.domain.models.evidence import RequirementJudgment

    s = await seed(client, session_factory, "claim1")
    await judged(session_factory, s, "partially_supported")
    await quoted(session_factory, s, "Python guru and 10x engineer")
    reason = f"{CLAIMED}: the resume says “Python guru and 10x engineer”."
    async with session_factory() as ss:
        await ss.execute(update(RequirementJudgment).values(reason=reason))
        await ss.commit()
    out = await story(client, s)
    [row] = out["requirements"]
    assert row["verdict"] == "claimed" and row["note"] == reason
    assert "Claimed, no detail: Python" in out["read"]
    from uuid import UUID

    from recruiter_ai.domain.repositories import TenantRepository
    from recruiter_ai.twin.search_room import journey
    async with session_factory() as ss:
        repo = TenantRepository(ss, UUID(s["org_id"]))
        goal = await repo.get_hiring_goal(UUID(s["goal_id"]))
        said = "\n".join(b.content for b in await journey.answer(repo, goal, journey.match("Is Asha's resume genuine?"), [UUID(s["app_id"])]))
    assert "claimed, no detail" in said


async def test_the_sum_of_the_jobs_is_shown(client, session_factory) -> None:
    from sqlalchemy import update

    from tests.test_interviewer_link import judged
    from recruiter_ai.domain.models.evidence import RequirementJudgment

    s = await seed(client, session_factory, "claim2")
    await judged(session_factory, s, "unknown")
    said = "Jobs on the resume add up to 1 year 6 months: Jul 2025 to now. You asked for 5 or more."
    async with session_factory() as ss:
        await ss.execute(update(RequirementJudgment).values(reason=said))
        await ss.commit()
    [row] = (await story(client, s))["requirements"]
    assert row["verdict"] == "open" and row["note"] == said
