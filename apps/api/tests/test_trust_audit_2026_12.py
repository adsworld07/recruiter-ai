"""Regression tests for the December 2026 response-quality and workflow audit.

Each block pins one finding so it cannot quietly return:
 1. the model's label never moves a candidate out of the lane eligibility decides;
 2. ABSENT, like CONTRADICTED, needs affirmative verified evidence;
 3. a search with no must-haves recommends no one;
 4. name masking withholds the name, not the candidate's skills;
 5. the model's note cannot call something missing or argue for another outcome;
 6. a recruiter's request is never turned into the opposite action;
 7. Search Room references resolve to the right people;
 8. answers cover the whole pool, not the newest 50;
 9. a screening answer only re-judges what it could change;
10. a candidate the Twin could not finish reading is put in front of a recruiter.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from sqlalchemy import select

from recruiter_ai.agents.shortlisting import ShortlistingAgent
from recruiter_ai.domain.enums import (
    CandidateFunctionMatch,
    DecisionType,
    EligibilityStatus,
    EvidenceState,
    ProcessingJobStatus,
    RequirementImportance,
    RequirementType,
)
from recruiter_ai.intelligence.eligibility import EligibilityResult, determine_eligibility
from recruiter_ai.intelligence.explanation import check_note, compose_explanation
from recruiter_ai.intelligence.fairness import mask_for_judgment
from recruiter_ai.intelligence.judgment_contracts import enforce_contradiction_contract
from recruiter_ai.twin.runtime import failure_message, select_rejudged
from recruiter_ai.twin.search_room import ranking, references
from recruiter_ai.twin.search_room.routing import stage_action

AGENT = ShortlistingAgent(None)


# ── 1. Lane follows eligibility ──────────────────────────────────────────

@pytest.mark.parametrize("proposed", [d.value for d in DecisionType] + ["review", "Reject", ""])
def test_model_label_never_moves_the_lane(proposed):
    eligible = EligibilityResult(EligibilityStatus.ELIGIBLE, "")
    pending = EligibilityResult(EligibilityStatus.PENDING, "must-have unknown")
    ineligible = EligibilityResult(EligibilityStatus.INELIGIBLE, "contradicted")
    assert AGENT.resolve_lane(eligible, proposed)[1] == "1"
    assert AGENT.resolve_lane(pending, proposed) == (DecisionType.NEEDS_INVESTIGATION.value, "2")
    assert AGENT.resolve_lane(pending, proposed, completed_screening=True) == (DecisionType.HOLD.value, "5")
    assert AGENT.resolve_lane(ineligible, proposed) == (DecisionType.NOT_RELEVANT.value, "3")


def test_explanation_never_says_not_progressing_for_an_eligible_candidate():
    eligible = EligibilityResult(EligibilityStatus.ELIGIBLE, "Candidate meets all assessed must-have requirements.")
    _, lane = AGENT.resolve_lane(eligible, DecisionType.NOT_RELEVANT.value)
    text = compose_explanation(lane=lane, eligibility_reason=eligible.reason,
                               must_haves=[("Python", "supported")], function_state={})
    assert text.startswith("Recommended for the shortlist")
    assert "Not progressing" not in text


# ── 2. ABSENT needs affirmative evidence ─────────────────────────────────

REQ_ID = uuid4()
K8S = NS(id=REQ_ID, name="Kubernetes", description="Runs workloads on Kubernetes",
         importance=RequirementImportance.MUST_HAVE, type=RequirementType.SKILL)


def _quote(state, text="q"):
    return NS(id=uuid4(), requirement_id=REQ_ID, verified=True, state=state, verbatim_text=text)


def _judge(state):
    return NS(state=state, reason="r", unknowns=[], contradictions=[], ownership_contradiction=None)


def _eligibility(state):
    return determine_eligibility([NS(requirement_id=REQ_ID, state=state)], [K8S], CandidateFunctionMatch.KNOWN_MATCH)


def test_absent_with_only_a_supporting_quote_is_not_a_rejection():
    q = _quote("supported")  # e.g. "Deployed services on EKS"
    state, reason, *_ = enforce_contradiction_contract(K8S, _judge(EvidenceState.ABSENT), [q], [q.id])
    assert state == EvidenceState.PARTIALLY_SUPPORTED.value
    assert "Downgraded from ABSENT" in reason
    assert _eligibility(state).status == EligibilityStatus.PENDING


def test_absent_with_only_an_adjacent_quote_is_not_established():
    q = _quote("adjacent")
    state, *_ = enforce_contradiction_contract(K8S, _judge(EvidenceState.ABSENT), [q], [q.id])
    assert state == EvidenceState.UNKNOWN.value


def test_absent_backed_by_a_quote_showing_absence_still_counts():
    q = _quote("absent", "No container experience; on-prem VMs only")
    state, *_ = enforce_contradiction_contract(K8S, _judge(EvidenceState.ABSENT), [q], [q.id])
    assert state == EvidenceState.ABSENT.value
    assert _eligibility(state).status == EligibilityStatus.INELIGIBLE


def test_unverified_absence_quote_does_not_count():
    q = _quote("absent")
    q.verified = False
    state, *_ = enforce_contradiction_contract(K8S, _judge(EvidenceState.ABSENT), [q], [q.id])
    assert state == EvidenceState.UNKNOWN.value


# ── 3. No must-haves, no recommendation ──────────────────────────────────

def test_search_without_must_haves_recommends_no_one():
    preferred = NS(id=uuid4(), name="Go", importance=RequirementImportance.PREFERRED, type=RequirementType.SKILL)
    result = determine_eligibility([], [preferred], CandidateFunctionMatch.KNOWN_MATCH)
    assert result.status == EligibilityStatus.PENDING and result.no_must_haves
    assert AGENT.resolve_lane(result, DecisionType.PROMISING.value) == (DecisionType.RECRUITER_REVIEW.value, "4")
    text = compose_explanation(lane="4", eligibility_reason=result.reason, must_haves=[], function_state={})
    assert "no must-have requirements" in text


# ── 4. Masking keeps skills ──────────────────────────────────────────────

def test_a_name_that_is_also_a_skill_keeps_the_skill():
    resume = (
        "RUBY SHARMA\n"
        "ruby.sharma@example.com | github.com/ruby-sharma | +91 98765 43210\n"
        "Ruby Developer, Acme (2018 - 2020)\n"
        "Skills: Ruby, Python, Go\n"
        "5 years Ruby on Rails.\n"
        "References: Sharma, Ruby"
    )
    out = mask_for_judgment(resume, candidate_name="Ruby Sharma").text
    assert out.splitlines()[0] == "[Candidate]"
    assert "ruby-sharma" not in out and "sharma" not in out.lower()
    for kept in ("Ruby Developer, Acme (2018 - 2020)", "Skills: Ruby, Python, Go", "5 years Ruby on Rails."):
        assert kept in out
    assert out.endswith("References: [Candidate]")


def test_verified_quotes_keep_the_skill():
    evidence = "Requirement R1:\nSource: resume\nQuote: Built Go microservices\n"
    assert "Built Go microservices" in mask_for_judgment(evidence, candidate_name="Rich Go").text


# ── 5. The model's note ──────────────────────────────────────────────────

MH = [("Kubernetes", "unknown"), ("Python", "supported"), ("SQL", "absent")]


@pytest.mark.parametrize("note", [
    "The candidate has no K8s experience.",
    "Kubernetes is not mentioned, which is a red flag.",
    "There is no sign of container orchestration work.",
    "Kubernetes experience is lacking.",
])
def test_notes_calling_unestablished_things_missing_are_dropped(note):
    assert check_note(note, lane="2", must_haves=MH) is not None


def test_note_may_name_what_was_judged_absent():
    assert check_note("Strong Python work; SQL is missing from the resume.", lane="3", must_haves=MH) is None


def test_verdict_checks_respect_negation_and_lane():
    assert "against" in check_note("Not a strong fit overall.", lane="2", must_haves=MH)
    assert check_note("Not a strong fit overall.", lane="3", must_haves=MH) is None
    assert "advancing" in check_note("A solid match; advance to interview.", lane="2", must_haves=MH)
    assert check_note("A solid match on Python.", lane="1", must_haves=MH) is None


# ── 6. Actions are never inverted ────────────────────────────────────────

@pytest.mark.parametrize("query,action", [
    ("Reject Rahul", "reject"),
    ("Not a fit, pass on Rahul", "reject"),
    ("Priya is not progressing", "reject"),
    ("Put Priya on hold", "hold"),
    ("Hold Rahul instead of rejecting", "hold"),
    ("Advance Priya, she was on hold too long", "advance"),
    ("Move Priya forward", "advance"),
    ("Shortlist Anil", "advance"),
    ("Don't reject Rahul yet", None),
    ("Do not advance Rahul", None),
    ("Rahul looks good, no need to hold him", None),
    ("Drop me a summary of Rahul", None),
])
def test_stage_action(query, action):
    assert stage_action(query) == action


# ── 7. References ────────────────────────────────────────────────────────

PEOPLE = [
    references.Candidate("c1", "Priya Sampleton"),
    references.Candidate("c2", "Priya Nair"),
    references.Candidate("c3", "Will Turner"),
    references.Candidate("c4", "Anil Kumar"),
    references.Candidate("c5", None),
]


def _history(*ids):
    return [NS(role="assistant", blocks=[{"type": "candidate_list", "candidates": [{"candidate_id": i} for i in ids]}])]


def test_pool_questions_are_not_hijacked_by_the_selected_candidate():
    for q in ("Who are the strongest candidates?", "What is the hiring bar?", "Compare the top candidates"):
        assert references.resolve(q, PEOPLE, selected_candidate_id="c4").candidate_ids == []


def test_everyday_words_are_not_names():
    assert references.resolve("Who will be the best hire?", PEOPLE).candidate_ids == []


def test_shared_first_name_asks_which_one():
    r = references.resolve("Tell me about Priya", PEOPLE)
    assert r.candidate_ids == [] and r.ambiguous and {c.candidate_id for c in r.ambiguous[0][1]} == {"c1", "c2"}


def test_full_name_and_lowercase_classifier_name_resolve():
    assert references.resolve("tell me about priya nair", PEOPLE).candidate_ids == ["c2"]
    assert references.resolve("tell me about anil", PEOPLE, classifier_names=["anil"]).candidate_ids == ["c4"]


def test_ordinals_and_plurals_use_the_last_list_shown():
    hist = _history("c4", "c1", "c3")
    assert references.resolve("Tell me more about the second one", PEOPLE, history=hist).candidate_ids == ["c1"]
    assert references.resolve("Compare the top two", PEOPLE, history=hist).candidate_ids == ["c4", "c1"]
    assert references.resolve("Compare them", PEOPLE, history=hist).candidate_ids == ["c4", "c1", "c3"]


def test_pronoun_means_the_selected_candidate_including_unnamed_ones():
    assert references.resolve("Why is she on hold?", PEOPLE, selected_candidate_id="c5").candidate_ids == ["c5"]


# ── 8. Whole pool ────────────────────────────────────────────────────────

def _ev(name, lane, *states):
    return NS(candidate_name=name, lane=lane, decided_by="twin", judgments=[
        NS(requirement_name=f"R{i}", importance="must_have", state=s) for i, s in enumerate(states, start=1)
    ])


def test_pool_summary_counts_everyone_read():
    evs = [_ev("A", "1", "supported", "supported"), _ev("B", "2", "supported", "unknown"),
           _ev("C", "3", "absent", "supported"), _ev("D", None)]
    text = ranking.compose_pool_summary(evs, total=4)
    assert text.startswith("3 of 4 read.")
    assert "- R1: 2 shown, 1 judged against" in text
    assert "- R2: 2 shown, 1 not established" in text


@pytest.mark.asyncio
async def test_search_candidates_is_not_capped_at_fifty(session):
    from tests.test_job_recovery import create_hiring_fixture
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.repositories import TenantRepository
    from recruiter_ai.twin.search_room.tools import search_candidates

    org_id, goal_id, *_ = await create_hiring_fixture(session)
    for i in range(70):
        cand = Candidate(id=uuid4(), organization_id=org_id, name=f"Person {i}", source="manual")
        session.add(cand)
        await session.flush()
        session.add(CandidateApplication(id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id,
                                         candidate_id=cand.id, source="manual", stage="applied"))
    await session.flush()
    result = await search_candidates(TenantRepository(session, org_id), goal_id)
    assert result.total == 71 and len(result.candidates) == 71


# ── 9. Post-screening re-judging ─────────────────────────────────────────

def test_screening_answer_only_rejudges_what_it_could_change():
    open_req, settled, answered, new = uuid4(), uuid4(), uuid4(), uuid4()
    prior = [NS(requirement_id=open_req, state="unknown"), NS(requirement_id=settled, state="supported"),
             NS(requirement_id=answered, state="supported")]
    rejudged = [NS(requirement_id=r, state="absent") for r in (open_req, settled, answered, new)]
    keep, kept_prior = select_rejudged(prior, rejudged, {answered})
    assert {j.requirement_id for j in keep} == {open_req, answered, new}
    assert kept_prior == [settled]


# ── 10. Failures reach a recruiter ───────────────────────────────────────

def test_failure_message_never_carries_exception_text():
    exc = RuntimeError("ProviderError 500: internal key=sk-123 at host gemini.internal")
    for retryable in (True, False):
        msg = failure_message(exc, retryable=retryable)
        assert "sk-123" not in msg and "ProviderError" not in msg and "not been judged" in msg


@pytest.mark.asyncio
async def test_interrupted_job_raises_one_attention_item(session, session_factory):
    from tests.test_job_recovery import create_hiring_fixture
    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.domain.models.candidate import CandidateProcessingJob
    from recruiter_ai.domain.processing_failures import INTERRUPTED, raise_processing_failed
    from recruiter_ai.domain.recovery import recover_stalled_candidate_jobs

    org_id, goal_id, app_id, artifact_id, run_id = await create_hiring_fixture(session)
    now = datetime.now(UTC)
    job = CandidateProcessingJob(
        id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
        resume_artifact_id=artifact_id, status=ProcessingJobStatus.RUNNING.value, current_stage="understanding",
        attempts=1, interruptions=1,  # its one automatic second go is used up (F4)
        started_at=now - timedelta(minutes=5), heartbeat_at=now - timedelta(minutes=5),
        lease_expires_at=now - timedelta(minutes=2), twin_run_id=run_id,
    )
    session.add(job)
    await session.commit()

    assert job.id in await recover_stalled_candidate_jobs(session_factory, reference_time=now)
    async with session_factory() as s:
        refreshed = await s.get(CandidateProcessingJob, job.id)
        assert refreshed.last_error_detail == INTERRUPTED
        await raise_processing_failed(s, refreshed, INTERRUPTED)  # idempotent
        await s.commit()
        items = (await s.execute(select(AttentionItem).where(AttentionItem.application_id == app_id))).scalars().all()
        assert len(items) == 1
        assert items[0].context["kind"] == "processing_failed" and items[0].status == "open"


# ── 11. Setting someone aside needs two agreeing readings ────────────────

class _OneAnswer:
    def __init__(self, **out):
        from recruiter_ai.intelligence.second_opinion import SecondOpinionResult
        self.out = SecondOpinionResult(**out)
        self.calls = 0

    async def complete_structured(self, **_):
        self.calls += 1
        return NS(output=self.out)


def _negative_case(first_state):
    req = NS(id=uuid4(), name="People management of engineers", description="Managed engineers",
             importance=RequirementImportance.MUST_HAVE)
    nice = NS(id=uuid4(), name="Incident management", description="x", importance=RequirementImportance.NICE_TO_HAVE)
    j = NS(requirement_id=req.id, state=first_state, reason="first", unknowns=[], contradictions=[{"text": "x"}])
    j_nice = NS(requirement_id=nice.id, state="absent", reason="first", unknowns=[], contradictions=[])
    return req, nice, j, j_nice


RESUME = "Led the technical work of five people; ran the weekly review and the planning (no direct reports)."


@pytest.mark.asyncio
async def test_second_reading_that_disagrees_keeps_the_candidate_in():
    from recruiter_ai.intelligence.second_opinion import confirm_negative_judgments
    req, nice, j, j_nice = _negative_case("contradicted")
    llm = _OneAnswer(state="adjacent", reason="Tech lead, not a manager.")
    trace = await confirm_negative_judgments(llm, requirements=[req, nice], judgments=[j, j_nice], evidence_rows=[],
                                             candidate_text=RESUME, original_texts=[RESUME])
    assert llm.calls == 1  # only the must-have is re-read
    assert j.state == "adjacent" and j.contradictions == [] and "Not held against" in j.reason
    assert j_nice.state == "absent"
    assert trace[0]["outcome"] == "downgraded to adjacent"
    eligibility = determine_eligibility([j], [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert eligibility.status == EligibilityStatus.PENDING


@pytest.mark.asyncio
async def test_negative_without_a_verifiable_quote_is_not_held_against_them():
    from recruiter_ai.intelligence.second_opinion import confirm_negative_judgments
    req, nice, j, _ = _negative_case("absent")
    llm = _OneAnswer(state="contradicted", reason="r", quote="Never managed anyone")  # not in the resume
    await confirm_negative_judgments(llm, requirements=[req], judgments=[j], evidence_rows=[],
                                     candidate_text=RESUME, original_texts=[RESUME])
    assert j.state == "unknown"


@pytest.mark.asyncio
async def test_two_agreeing_readings_with_a_real_quote_stand():
    from recruiter_ai.intelligence.second_opinion import confirm_negative_judgments
    req, nice, j, _ = _negative_case("contradicted")
    llm = _OneAnswer(state="contradicted", reason="r", quote="(no direct reports)")
    trace = await confirm_negative_judgments(llm, requirements=[req], judgments=[j], evidence_rows=[],
                                             candidate_text=RESUME, original_texts=[RESUME])
    assert j.state == "contradicted" and trace[0]["outcome"] == "confirmed"


@pytest.mark.asyncio
async def test_supported_second_reading_never_establishes_a_must_have_alone():
    from recruiter_ai.intelligence.second_opinion import confirm_negative_judgments
    req, nice, j, _ = _negative_case("absent")
    llm = _OneAnswer(state="supported", reason="r")
    await confirm_negative_judgments(llm, requirements=[req], judgments=[j], evidence_rows=[],
                                     candidate_text=RESUME, original_texts=[RESUME])
    assert j.state == "partially_supported"
