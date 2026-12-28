"""Open questions about a search, answered from its record (live eval, 2026-12-14).

The model points at facts; everything shown is checked against the facts it
cited. These tests cover the checks, the facts, and the questions that were
answered wrongly by the live model run.
"""

from __future__ import annotations

import json

import pytest

from tests.test_search_room_trust import _ask, _classify, room  # noqa: F401
from recruiter_ai.twin.search_room import criteria, interview_prep, journey, ranking, references, routing
from recruiter_ai.twin.search_room.classifier import QueryIntent, _keyword_classify
from recruiter_ai.twin.search_room.open_question import claims_action, problem_with
from recruiter_ai.twin.search_room.record import Fact

PRIYA = Fact("person.1", "Priya Sampleton (shortlisted by you). Must-haves shown: Python, Node.js; not established: SQL.", "Priya Sampleton")
KUNAL = Fact("person.2", "Kunal Thakur (on hold). Must-haves partly shown: Python; contradicted: SQL.", "Kunal Thakur")
TOTAL = Fact("pool.total", "60 candidates are in this role.")
PEOPLE = ["Priya Sampleton", "Kunal Thakur"]
REQS = ["Python", "SQL", "Node.js"]


def _problem(answer, *facts, query=""):
    return problem_with(answer, list(facts), people=PEOPLE, requirements=REQS, query=query)


@pytest.mark.parametrize(("answer", "facts"), [
    ("There are 60 candidates in this role.", [TOTAL]),
    ("Priya Sampleton is shortlisted and shows Python and Node.js.", [PRIYA]),
    ("SQL is not established for Priya Sampleton.", [PRIYA]),
    ("Kunal is on hold; Python is partly shown.", [KUNAL]),
])
def test_a_sentence_the_facts_support_is_shown(answer, facts) -> None:
    assert _problem(answer, *facts) is None


@pytest.mark.parametrize(("answer", "facts", "why"), [
    ("There are 61 candidates.", [TOTAL], "number_not_in_facts"),
    ("Three candidates are ready.", [TOTAL], "number_not_in_facts"),
    ("Kunal Thakur is in this role.", [TOTAL], "person_not_in_facts"),
    ("Kunal Thakur is shortlisted.", [KUNAL], "outcome_not_in_facts"),
    ("Priya Sampleton shows SQL.", [PRIYA], "overstates_requirement"),
    ("Kunal knows Python well.", [KUNAL], "overstates_requirement"),
    ("Priya Sampleton lacks SQL.", [PRIYA], "calls_missing"),
    ("I have successfully recorded the note.", [TOTAL], "claims_action"),
    ("", [TOTAL], "empty"),
])
def test_a_sentence_the_facts_do_not_support_is_dropped(answer, facts, why) -> None:
    assert _problem(answer, *facts) == why


def test_only_the_twins_own_claims_to_have_acted_are_refused() -> None:
    assert claims_action("I've emailed Priya.") and claims_action("I will schedule the interview.")
    assert not claims_action("Priya Sampleton was emailed an invitation on 13 December.")


@pytest.mark.parametrize("q", [
    "How many openings do we have?", "How many people applied this week?", "how many came from naukri", "how many days in office",
    "who is interviewing Priya Sampleton?", "who has interviews coming up?",
])
def test_counts_and_whos_that_are_not_about_the_pool_go_to_the_model(q) -> None:
    assert _keyword_classify(q) is None


@pytest.mark.parametrize(("q", "intent"), [
    ("How many candidates applied?", QueryIntent.STATISTICAL_QUERY),
    ("how many are on hold?", QueryIntent.STATISTICAL_QUERY),
    ("Who are the strongest candidates?", QueryIntent.CANDIDATE_SEARCH),
    ("who would you hire and why?", QueryIntent.CANDIDATE_SEARCH),
    ("which candidates haven't been read yet?", QueryIntent.CANDIDATE_SEARCH),
    ("what are the must-haves", QueryIntent.HIRING_BAR),
])
def test_plain_pool_questions_stay_deterministic(q, intent) -> None:
    assert _keyword_classify(q) == intent


@pytest.mark.parametrize(("q", "lane"), [
    ("Who is on hold?", "held"), ("who is not progressing", "3"), ("show me the candidates who need my review", "4"),
    ("which candidates haven't been read yet?", None),
])
def test_one_group_is_listed_not_ranked(q, lane) -> None:
    assert ranking.lane_asked(q) == (True, lane)


def test_your_own_decisions_are_told_apart_from_the_twins() -> None:
    assert ranking.yours_asked("Who have I rejected?") == "3"
    assert ranking.yours_asked("who did I shortlist myself") == "1"
    assert ranking.yours_asked("Who should I shortlist?") is None


def test_the_number_asked_for_is_respected() -> None:
    assert ranking.top_n("top 5 candidates") == 5 and ranking.top_n("top candidates") == 3 and ranking.top_n("top 50") == 10


@pytest.mark.parametrize(("q", "wants"), [
    ("Email Priya Sampleton about an interview", True), ("Can you schedule a call with Divya?", True),
    ("send kunal thakur a rejection", True), ("Did we email Priya Sampleton?", False), ("Has Priya been contacted?", False),
])
def test_asking_whether_someone_was_contacted_is_not_asking_to_contact_them(q, wants) -> None:
    assert routing.wants_contact(q) is wants


def test_requests_about_a_person_stay_about_that_person() -> None:
    assert routing.refine_intent(QueryIntent.EXTERNAL_SOURCING, "whatsapp rohan gupta", has_candidate=True) == QueryIntent.CANDIDATE_DETAIL
    assert routing.refine_intent(QueryIntent.HIRING_BAR, "what would make Rahul a yes?", has_candidate=True) == QueryIntent.EVALUATION_EXPLANATION
    people = [references.Candidate("1", "Anita Testwell"), references.Candidate("2", "Anita Kulkarni")]
    assert references.resolve("anita's evaluation?", people).ambiguous


@pytest.mark.parametrize(("q", "note"), [
    ("Add a note to Kunal Thakur: strong system design answers", "strong system design answers"),
    ("make a note on kunal thakur that he can join in march", "he can join in march"),
    ("please add a note for Kunal - prefers remote", "prefers remote"),
    ("add a note to Kunal Thakur", None),
])
def test_a_note_keeps_the_recruiters_words(q, note) -> None:
    assert routing.note_text(q, "Kunal Thakur") == note


@pytest.mark.parametrize("q", [
    "What should I do next?", "what needs my attention today", "what's pending", "next steps?", "where should I start",
    "what's the next step for Divya Nair?",
])
def test_next_steps_come_from_the_record(q) -> None:
    assert journey.match(q) == journey.JourneyQuestion("next")


def test_next_interviews_are_not_next_steps() -> None:
    assert journey.match("what are the next interviews?") == journey.JourneyQuestion("upcoming")


def test_a_mention_is_found_in_singular_or_plural() -> None:
    assert criteria.mention_pattern("payments").search("Built payment reconciliation")
    assert criteria.mention_pattern("payment").search("Payments platform")
    assert not criteria.mention_pattern("aws").search("aw")
    assert criteria.read("who knows kubernetes too?").subject == "kubernetes"
    assert criteria.read("Who doesn't have Python?").missing and not criteria.read("Who has Python?").missing


def test_interview_questions_must_be_about_the_work() -> None:
    assert interview_prep.usable("Can you walk me through a schema you designed?")
    assert not interview_prep.usable("Are you married?")
    assert not interview_prep.usable("How old were you when you learned Python?")
    assert not interview_prep.usable("Your resume lacks Python experience; why?")
    assert not interview_prep.usable("Tell me about Python.")


def _script(provider, **by_schema):
    async def answer(*, model, system, messages, json_schema, schema_name):
        provider_calls.append((schema_name, json.dumps(messages)))
        return by_schema[schema_name]

    provider_calls: list = []
    provider.complete_json = answer
    return provider_calls


@pytest.mark.asyncio
async def test_an_open_question_is_answered_from_the_facts_it_cites(client, room) -> None:  # noqa: F811
    goal_id, provider, _ = room
    calls = _script(provider, ClassificationResult=_classify("search_question"), RecordAnswer=json.dumps(
        {"answerable": True, "fact_ids": ["job.openings"], "answer": "This search is hiring 1 person."}))
    msg, text = await _ask(client, goal_id, provider, [], "How many openings do we have?")
    assert msg["intent"] == "search_question" and text.startswith("This search is hiring 1 person.")
    assert "[pool.total] 60 candidates are in this role." in calls[-1][1]


@pytest.mark.asyncio
async def test_an_unsupported_sentence_is_replaced_by_the_fact(client, room) -> None:  # noqa: F811
    goal_id, provider, _ = room
    _script(provider, ClassificationResult=_classify("search_question"), RecordAnswer=json.dumps(
        {"answerable": True, "fact_ids": ["job.openings"], "answer": "This search is hiring 7 people."}))
    _, text = await _ask(client, goal_id, provider, [], "How many openings do we have?")
    assert "7" not in text and "This search is hiring 1 person." in text


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [
    {"answerable": False, "fact_ids": [], "answer": "Usually 30 days."},
    {"answerable": True, "fact_ids": ["made.up"], "answer": "Usually 30 days."},
])
async def test_what_is_not_recorded_is_said_to_be_not_recorded(client, room, reply) -> None:  # noqa: F811
    goal_id, provider, _ = room
    _script(provider, ClassificationResult=_classify("search_question"), RecordAnswer=json.dumps(reply))
    msg, text = await _ask(client, goal_id, provider, [], "What notice period can we accept?")
    assert msg["intent"] == "clarification" and "30 days" not in text
    assert "isn't recorded in this role" in json.dumps(msg["blocks"])


@pytest.mark.asyncio
async def test_a_filter_that_matches_no_one_never_says_the_search_is_empty(client, room) -> None:  # noqa: F811
    """Live: "which candidates are missing PostgreSQL?" over 60 people was
    answered "No candidates have been added to this role yet."."""
    goal_id, provider, _ = room
    classified = json.loads(_classify("candidate_search"))
    classified["characteristic_states"] = [{"name": "Python", "state": "absent"}]
    _script(provider, ClassificationResult=json.dumps(classified))
    _, text = await _ask(client, goal_id, provider, [], "list the ones missing python")
    assert "No candidates have been added" not in text
    assert "0 of 60 were judged absent or contradicted on Python; for 59 the resume doesn't say." in text


@pytest.mark.asyncio
async def test_someone_who_has_not_applied_is_not_called_unread(client, room, session_factory) -> None:  # noqa: F811
    """D32: a person added without a resume is held until they apply."""
    from sqlalchemy import update

    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.evidence import RequirementJudgment

    goal_id, provider, apps = room
    held = apps["Person 10"]
    async with session_factory() as s:
        await s.execute(update(CandidateApplication).where(CandidateApplication.id == held).values(stage="sourced", current_lane=None))
        await s.execute(RequirementJudgment.__table__.delete().where(RequirementJudgment.application_id == held))
        await s.commit()
    _script(provider, ClassificationResult=_classify("candidate_detail", names=["Person 10"]))
    _, text = await _ask(client, goal_id, provider, [], "Tell me about Person 10", selected=held)
    assert "hasn't applied yet" in text
    _, text = await _ask(client, goal_id, provider, [], "How many candidates applied?")
    assert "- added by your team, not applied yet: 1" in text and "not read yet" not in text


TITLE = Fact("job.title", "The role is Senior Backend Engineer.")


@pytest.mark.parametrize(("answer", "problem"), [
    ("The role is Senior Backend Engineer.", None),
    ("The search for Senior Backend Engineer has 60 candidates.", None),
    ("The role is Senior Project Backend Engineer.", "name_not_in_facts"),
    ("There are 60 candidates, mostly from Northwind.", "name_not_in_facts"),
])
def test_a_name_the_record_does_not_hold_is_never_shown(answer, problem) -> None:
    got = problem_with(answer, [TOTAL], people=PEOPLE, requirements=REQS, title=TITLE.text)
    assert got == problem


def test_short_names_count_as_naming_the_requirement() -> None:
    assert criteria.asks_about("are we being too strict on postgres?", "PostgreSQL")
    assert criteria.asks_about("is k8s a must-have", "Kubernetes")
    assert not criteria.asks_about("is google cloud a must-have", "Go")


def test_whether_the_bar_is_too_high_is_answered_from_the_pool() -> None:
    assert routing.refine_intent(QueryIntent.HIRING_BAR, "are we being too strict on postgres?", has_candidate=False) == QueryIntent.POOL_ANALYSIS
    assert routing.refine_intent(QueryIntent.HIRING_BAR, "what are the must-haves?", has_candidate=False) == QueryIntent.HIRING_BAR


def test_the_interviewer_asked_about_is_not_the_topic() -> None:
    assert journey.match("what did Asha Menezes say about Kunal?").topic == ("Kunal",)
