"""G1 follow-up: a strong interview could not lift a candidate the Twin had
planned a screening question for.

The resume read of a candidate with an open must-have ends with a screening
question waiting for the recruiter's approval (the job is ``waiting``,
``waiting_for = "recruiter"``). Nothing has been sent, so the candidate is not
"waiting on a screening answer" (D76). The re-judgment skipped every job that
was not ``completed``, so the interview was never read into the judgment.

Pinned here, for such a candidate:
- a concrete verified answer raises the must-have and the lane;
- a hedge, a rating with no note, or a quote that is not in the transcript changes nothing;
- an interview that shows what the resume denied goes to "Needs you" (lane 4);
- the planned question is left exactly as it was: nothing is sent, withdrawn or approved;
- once the question has been sent, the candidate IS waiting on an answer, and
  the interview is not read in (D76 as approved).
"""

from __future__ import annotations

import pytest
from uuid import uuid4

from sqlalchemy import select

from tests.interview_rejudge_support import snapshot
from tests.test_interview_rejudgment import (
    DENIES,
    STRONG,
    VAGUE,
    candidate,
    decisions,
    gateway_of,
    interview,
    open_kinds,
    outward,
    state_of,
    twin_lines,
)
from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.intelligence import interview_evidence as ie

QUESTION = "Tell us about a time you ran workloads on Kubernetes."
HEDGE = "I would have to learn Kubernetes first, I have mostly watched other people run it."


async def waiting_on(session_factory, ids) -> tuple[str, str, list[str]]:
    """The resume job's status, who the candidate waits for, and the planned question's send states."""
    async with session_factory() as s:
        job = await s.get(CandidateProcessingJob, ids["job"])
        app = await s.get(CandidateApplication, ids["app"])
        comms = (await s.execute(select(InvestigationCommunication.status).join(
            Investigation, Investigation.id == InvestigationCommunication.investigation_id).where(
            Investigation.application_id == ids["app"]))).scalars().all()
        return job.status, app.waiting_for, sorted(comms)


async def planned(session_factory, settings, **kw):
    ids, model = await candidate(session_factory, settings, question=QUESTION, **kw)
    assert await waiting_on(session_factory, ids) == ("waiting", "recruiter", ["pending_approval"])
    return ids, model


@pytest.mark.asyncio
async def test_a_strong_interview_raises_a_candidate_whose_question_awaits_approval(session_factory, settings) -> None:
    ids, model = await planned(session_factory, settings)
    [before] = await decisions(session_factory, ids)
    assert before.lane == "2" and await state_of(session_factory, ids, "kubernetes") == "unknown"
    items = await open_kinds(session_factory, ids)

    await interview(session_factory, ids, model, STRONG)

    assert await state_of(session_factory, ids, "kubernetes") == "supported"
    old, new = await decisions(session_factory, ids)
    assert new.lane == "1" and new.supersedes_decision_id == old.id
    [line] = await twin_lines(session_factory, ids)
    assert line.startswith(f"After the interview I now read Kubernetes as shown: “{STRONG}”")
    # The planned question is untouched: still the recruiter's to approve, never sent or withdrawn.
    assert await waiting_on(session_factory, ids) == ("waiting", "recruiter", ["pending_approval"])
    assert "screening_approval" in await open_kinds(session_factory, ids)
    assert set(await open_kinds(session_factory, ids)) <= set(items)
    out = await outward(session_factory, ids)
    assert out["messages"] == 0 and out["outbox"] == 0 and out["interviews"] == 0 and out["stage"] == "applied"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [VAGUE, HEDGE])
async def test_a_hedge_changes_nothing_while_the_question_awaits_approval(session_factory, settings, answer) -> None:
    ids, model = await planned(session_factory, settings)
    before = await snapshot(session_factory, ids)
    await interview(session_factory, ids, model, answer)
    assert await snapshot(session_factory, ids) == before
    assert await twin_lines(session_factory, ids) == []


def test_a_hedge_is_neither_content_nor_a_denial() -> None:
    assert not ie.has_content(HEDGE)
    assert not ie.counts("denies", HEDGE) and not ie.counts("shows", HEDGE)


@pytest.mark.asyncio
async def test_a_rating_with_no_note_changes_nothing_while_the_question_awaits_approval(session_factory, settings) -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from recruiter_ai.domain.models.journey import InterviewFeedback
    from recruiter_ai.twin.interview_rejudge import rejudge_from_interview

    ids, model = await planned(session_factory, settings)
    before = await snapshot(session_factory, ids)
    async with session_factory() as s:
        s.add(InterviewFeedback(id=uuid4(), organization_id=ids["org"], application_id=ids["app"], hiring_goal_id=ids["goal"],
                                status="submitted", interviewer_name="Dev Rao", interview_type="Technical",
                                ratings=[{"requirement_id": str(ids["reqs"]["kubernetes"]), "name": "Kubernetes", "rating": 4}],
                                recommendation="strongly_recommend", author_user_id=ids["user"], submitted_at=datetime.now(UTC)))
        await s.commit()
    result = await rejudge_from_interview({"session_factory": session_factory, "llm_gateway": gateway_of(model)},
                                          ids["app"], trigger="interview_feedback")
    assert result["status"] == "nothing_new"
    assert await snapshot(session_factory, ids) == before


@pytest.mark.asyncio
async def test_a_quote_not_in_the_transcript_changes_nothing_while_the_question_awaits_approval(session_factory, settings) -> None:
    ids, model = await planned(session_factory, settings)
    before = await snapshot(session_factory, ids)
    # The model points to words the candidate never said; the transcript holds only a vague answer.
    from tests.test_interview_rejudgment import talk

    await interview(session_factory, ids, model, VAGUE, quote=STRONG, transcript=talk(VAGUE))
    assert await snapshot(session_factory, ids) == before


@pytest.mark.asyncio
async def test_an_interview_that_shows_and_denies_goes_to_needs_you(session_factory, settings) -> None:
    """Sources that disagree are never settled by either one (D77): here the
    candidate's own two answers. (A resume denial meets no planned question:
    that candidate is already "not a match", tested in test_interview_rejudgment.)"""
    from tests.test_interview_rejudgment import requirement_number

    ids, model = await planned(session_factory, settings)
    number = await requirement_number(session_factory, ids, "Kubernetes")
    transcript = (f"Dev Rao: Tell me about Kubernetes in your last role.\nAsha Testcase: {STRONG}\n"
                  f"Dev Rao: And in the team before that?\nAsha Testcase: {DENIES}\n")
    model.brief = [{"requirement": number, "stance": "shows", "quote": STRONG, "turn": 1},
                   {"requirement": number, "stance": "denies", "quote": DENIES, "turn": 3}]
    await interview(session_factory, ids, model, STRONG, transcript=transcript, keep=True)
    latest = (await decisions(session_factory, ids))[-1]
    assert latest.lane == "4" and await state_of(session_factory, ids, "kubernetes") == "unknown"
    assert "your call" in (await twin_lines(session_factory, ids))[-1]


@pytest.mark.asyncio
async def test_once_the_question_is_sent_the_interview_waits_for_the_answer(client, app, session_factory, settings) -> None:
    """D76 as approved: a candidate waiting on a screening answer is not re-judged."""
    ids, model = await planned(session_factory, settings)
    async with session_factory() as s:
        a = await s.get(CandidateApplication, ids["app"])
        a.waiting_for = "screening_response"  # what approving and sending the question records
        await s.commit()
    before = await snapshot(session_factory, ids)
    await interview(session_factory, ids, model, STRONG)
    assert await snapshot(session_factory, ids) == before
    from recruiter_ai.twin.interview_rejudge import rejudge_from_interview

    result = await rejudge_from_interview({"session_factory": session_factory, "llm_gateway": gateway_of(model)},
                                          ids["app"], trigger="interview_brief")
    assert result == {"status": "skipped", "why": "waiting on the candidate's screening answer"}


# ─────────────────── what counts as content: a short regular past verb 


@pytest.mark.parametrize("quote", [
    # "used" has only two letters before -ed, and was never read as an act.
    "For the map page I used plain links, wrote the keyboard order down, "
    "and checked it with a screen reader twice.",
    "I used Terraform to move our staging stack to AWS in a week.",
    "We aimed the cache at the read path and cut p95 latency in half.",
    # "need" reads as no act, and does not hide the act that follows it.
    "I need to say that I migrated the ledger to PostgreSQL 16 myself.",
])
def test_a_short_regular_past_verb_says_what_was_done(quote: str) -> None:
    assert ie.has_content(quote)


@pytest.mark.parametrize("quote", [
    "I used to want to learn Kubernetes properly one day.",  # a habit and a wish, not an act
    "I need a team that takes on-call seriously, honestly.",
    "I was on call for the parcel tracker.",  # a duty held, not what was done: unchanged on purpose
])
def test_still_not_content(quote: str) -> None:
    assert not ie.has_content(quote)


# ─────────── a hedged or qualified negative is not a denial 

SOFT_NEGATIVES = [
    "I sat in on the planning; I would not say I led it.",
    "We did not get many visits that year, so I would mostly guess what people needed.",
    "We changed the page often; I think it got better, but we did not really check.",
    "I would have to learn Kubernetes first, I haven't run anything large on it.",
]


@pytest.mark.parametrize("quote", SOFT_NEGATIVES)
def test_a_hedged_negative_never_contradicts_and_is_discussed_not_shown(quote: str) -> None:
    assert not ie.firmly_denies(quote)
    assert not ie.counts("denies", quote)
    assert ie.discussed_not_shown([{"stance": "denies", "quote": quote}])


@pytest.mark.parametrize("quote", [
    DENIES,
    "I haven't used React at work; we only had Angular.",
    "I have never run a pricing experiment.",
])
def test_a_plain_denial_still_counts(quote: str) -> None:
    assert ie.firmly_denies(quote) and ie.counts("denies", quote)


def _row(source, state, text):
    from types import SimpleNamespace as NS

    return NS(id=uuid4(), source_type=source, state=state, verbatim_text=text, verified=True, source_locator={})


def _judged(state):
    from types import SimpleNamespace as NS

    return NS(state=state, reason="r", unknowns=[], contradictions=[])


@pytest.mark.parametrize("quote", SOFT_NEGATIVES)
def test_a_hedged_negative_on_an_open_requirement_keeps_it_open(quote: str) -> None:
    out = ie.apply_interview_rules(name="X", prior_state="unknown", judged=_judged("contradicted"),
                                   interview_rows=[_row(ie.INTERVIEW, "contradicted", quote)], other_rows=[])
    assert out.kind == "kept"


def test_a_plain_denial_on_an_open_requirement_still_contradicts() -> None:
    out = ie.apply_interview_rules(name="X", prior_state="unknown", judged=_judged("contradicted"),
                                   interview_rows=[_row(ie.INTERVIEW, "contradicted", DENIES)], other_rows=[])
    assert out.kind == "contradicted"


def test_a_hedged_negative_against_a_resume_that_shows_it_is_left_as_g1_built_it() -> None:
    """Pending D81: whether a qualified negative may flag a disagreement (lane 4,
    never a rejection). Unchanged here: it still does, as G1 was approved."""
    resume = _row("resume", "supported", "Visited 12 users before the last redesign.")
    out = ie.apply_interview_rules(name="User research", prior_state="supported", judged=_judged("supported"),
                                   interview_rows=[_row(ie.INTERVIEW, "contradicted", SOFT_NEGATIVES[1])],
                                   other_rows=[resume])
    assert out.kind == "conflict"


@pytest.mark.parametrize("prior", ["supported", "partially_supported"])
def test_a_strong_resume_with_a_weak_interview_never_moves_up(prior: str) -> None:
    resume = _row("resume", prior, "Moved our Kubernetes workloads to 12 new machines.")
    for quote in (VAGUE, HEDGE, "Kubernetes is honestly my strongest skill."):
        out = ie.apply_interview_rules(name="K", prior_state=prior, judged=_judged("supported"),
                                       interview_rows=[], other_rows=[resume])
        assert out.kind == "kept", quote
        assert not ie.counts("shows", quote)  # a quote with no content never becomes a row at all
