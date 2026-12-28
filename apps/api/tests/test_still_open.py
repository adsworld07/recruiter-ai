"""D95: "On hold" is only ever the recruiter's decision. The Twin's own read,
when it can't settle someone, is "Still open"."""

import pytest
from uuid import uuid4

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.domain.models.user import User
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.intelligence.explanation import compose_explanation, outcome_label, readable
from recruiter_ai.platform.quality import LANE_NAMES
from recruiter_ai.twin.search_room import engine, pool_filter, ranking
from recruiter_ai.twin.search_room.classifier import QueryIntent, _keyword_classify
from recruiter_ai.twin.search_room.tools import CandidateEvaluationResult, CandidateStatistics, get_candidate_statistics


def _ev(name: str, lane: str, by: str) -> CandidateEvaluationResult:
    return CandidateEvaluationResult(candidate_id=name, application_id=name, hiring_goal_id="g", candidate_name=name, lane=lane, decided_by=by)


def test_the_twins_read_is_still_open_and_yours_is_on_hold() -> None:
    assert ranking.status_label(_ev("Asha", "5", "twin")) == "still open"
    assert ranking.status_label(_ev("Kunal", "5", "recruiter")) == "on hold, your decision"
    assert outcome_label("5") == "Still open" and LANE_NAMES["5"] == "Still open"
    text = compose_explanation(lane="5", eligibility_reason="", must_haves=[("Go", "unknown")], function_state={"function_match": "known_match"})
    assert text.startswith("Still open. Not established either way: Go.")


@pytest.mark.parametrize(("stored", "read"), [
    ("On hold. Not established either way: Go.", "Still open. Not established either way: Go."),
    ("Good background. On hold. Shown in the resume: Go.", "Good background. Still open. Shown in the resume: Go."),
    ("That moves them from “On hold” to “Needs your review”.", "That moves them from “Still open” to “Needs your review”."),
    ("They stay at “On hold”.", "They stay at “Still open”."),
    # Your own words are never rewritten.
    ("On hold. Waiting for the client.", "On hold. Waiting for the client."),
    ("On hold until the budget is signed.", "On hold until the budget is signed."),
])
def test_reads_saved_before_the_new_name_use_it_too(stored, read) -> None:
    assert readable(stored) == read


@pytest.mark.parametrize(("q", "lane"), [
    ("Who is on hold?", "held"), ("how many are on hold?", "held"),
    ("Who is still open?", "5"), ("who's still open", "5"), ("which candidates are still open?", "5"), ("how many are still open?", "5"),
    ("which candidates added this week are still open?", "5"), ("who from Naukri is still open?", "5"),
])
def test_each_name_asks_for_its_own_people(q, lane) -> None:
    assert ranking.lane_asked(q) == (True, lane)
    assert _keyword_classify(q) == (QueryIntent.STATISTICAL_QUERY if q.startswith("how many") else QueryIntent.CANDIDATE_SEARCH)


@pytest.mark.parametrize("q", [
    "is this role still open?", "which roles are still open?", "who is still open to relocating?", "how many interviews are still open?",
    "what is still open for Priya?", "which must-haves are still open?", "what questions are still open?", "the role is still open, right?",
])
def test_other_things_that_are_still_open_are_not_this_group(q) -> None:
    assert ranking.lane_asked(q) == (False, None)


def test_a_combined_question_tells_the_two_apart() -> None:
    held = pool_filter.read("Which Naukri candidates are on hold?", ["Go"])
    unsettled = pool_filter.read("Which Naukri candidates are still open?", ["Go"])
    assert [(c.kind, c.value) for c in held.conditions] == [("source", "naukri"), ("lane", "held")]
    assert [(c.kind, c.value) for c in unsettled.conditions] == [("source", "naukri"), ("lane", "5")]
    assert unsettled.answers and pool_filter.label(unsettled.conditions[1]) == "still open"


def test_the_pool_summary_counts_them_apart() -> None:
    text = ranking.compose_pool_summary([_ev("A", "5", "twin"), _ev("B", "5", "twin"), _ev("C", "5", "recruiter")], total=3)
    assert "2 are still open; 1 is on hold." in text


def test_counts_name_each_group() -> None:
    stats = CandidateStatistics(total_candidates=5, by_lane={"held": 1, "5": 2, "3": 2})
    said = engine._lane_counts(stats, "how many are on hold?")[0].content
    assert said == "1 of 5 is on hold.\nAll 5 candidates:\n- still open: 2\n- on hold: 1\n- not a match: 2"
    assert engine._lane_counts(stats, "how many are still open?")[0].content.startswith("2 of 5 are still open.")


@pytest.fixture
async def pool(session_factory):
    """Three people in the same internal lane: the Twin couldn't settle two, the recruiter put one on hold."""
    async with session_factory() as s:
        org, user = Organization(id=uuid4(), name="D95"), User(id=uuid4(), email=f"{uuid4().hex}@t.invalid", password_hash="!", name="R")
        s.add_all([org, user])
        await s.flush()
        goal = HiringGoal(id=uuid4(), organization_id=org.id, created_by=user.id, title="Engineer", description_raw="x", status="published")
        s.add(goal)
        await s.flush()
        run = TwinRun(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, status="completed", runtime_version="t",
                      model_config_version="t", prompt_version="t", context_snapshot={})
        s.add(run)
        for name, by in (("Asha Rao", "twin"), ("Dev Nair", "twin"), ("Kunal Thakur", f"recruiter:{user.id}")):
            c = Candidate(id=uuid4(), organization_id=org.id, name=name, source="import")
            s.add(c)
            await s.flush()
            app = CandidateApplication(id=uuid4(), organization_id=org.id, candidate_id=c.id, hiring_goal_id=goal.id, source="upload", current_lane="5")
            s.add(app)
            await s.flush()
            d = Decision(organization_id=org.id, application_id=app.id, hiring_goal_id=goal.id, twin_run_id=run.id, decision_type="hold",
                         eligibility_status="pending", next_action="none" if by == "twin" else "recruiter_hold", decision_policy_version="t",
                         evidence_ids=[], requirement_states={}, function_state={}, lane="5", reason="x", created_by=by)
            s.add(d)
            await s.flush()
            app.current_decision_id = d.id
        await s.commit()
        return org.id, goal.id


async def test_the_record_counts_and_lists_them_apart(pool, session_factory) -> None:
    org_id, goal_id = pool
    async with session_factory() as s:
        repo = TenantRepository(s, org_id)
        assert (await get_candidate_statistics(repo, goal_id)).by_lane == {"5": 2, "held": 1}

        async def names(q: str) -> list[str]:
            found = await pool_filter.apply(repo, goal_id, pool_filter.read(q, []))
            return sorted(e.candidate_name for e in found.people)

        assert await names("which candidates added today are on hold?") == ["Kunal Thakur"]
        assert await names("which candidates added today are still open?") == ["Asha Rao", "Dev Nair"]
