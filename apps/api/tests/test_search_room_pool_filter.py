"""Conditions combined across the pool ("from Naukri and recommended")."""

from __future__ import annotations

import pytest

from recruiter_ai.twin.search_room import criteria, pool_filter, routing
from recruiter_ai.twin.search_room.classifier import QueryIntent

REQS = ["Python", "PostgreSQL", "Kubernetes", "AWS"]


def _read(q):
    f = pool_filter.read(q, REQS)
    return None if f is None else [f"{'' if c.want else 'not '}{c.kind}:{c.value or ''}".rstrip(":") for c in f.conditions]


@pytest.mark.parametrize(("query", "conditions"), [
    ("who applied from naukri and is recommended?", ["source:naukri", "lane:1"]),
    ("Which Naukri candidates are on hold?", ["source:naukri", "lane:held"]),
    ("who has Python but isn't shortlisted?", ["requirement:Python", "not lane:1"]),
    ("recommended candidates who haven't been contacted", ["lane:1", "not contacted"]),
    ("which recommended candidates know aws", ["lane:1", "requirement:AWS"]),
    ("who from LinkedIn doesn't have postgres", ["source:linkedin", "not requirement:PostgreSQL"]),
    ("candidates without aws on the shortlist", ["not requirement:AWS", "lane:1"]),
    ("how many recommended candidates came from linkedin?", ["lane:1", "source:linkedin"]),
    ("who applied this week and is recommended", ["added:7", "lane:1"]),
    ("who was interviewed but has no feedback", ["interviewed", "not feedback"]),
    ("Naukri candidates who know java", ["source:naukri", "mention:java"]),
    ("who hasn't been interviewed yet?", ["not interviewed"]),
    ("who has neither python nor postgres", ["not requirement:Python", "not requirement:PostgreSQL"]),
    ("who has AWS but not Kubernetes", ["requirement:AWS", "not requirement:Kubernetes"]),
    ("who are the top 3 from naukri?", ["source:naukri"]),
    ("which linkedin applicants have we not spoken to yet", ["source:linkedin", "not contacted"]),
    ("does anyone recommended have payments experience", ["lane:1", "mention:payments"]),
    ("who worked at a fintech and is recommended", ["lane:1", "mention:fintech"]),
    ("how many people did I reject?", ["yours:3"]),
])
def test_every_condition_is_read(query, conditions) -> None:
    got = _read(query)
    assert got == conditions
    assert pool_filter.read(query, REQS).answers


@pytest.mark.parametrize("query", [
    "who from naukri in mumbai is recommended?",   # "mumbai" is not something it can filter on
    "which recommended candidates from linkedin are cheapest",
    "who has the strongest PostgreSQL evidence?",
    "Who should I interview first?",
    "who is on hold?",                              # one lane has its own answer
    "who has python and aws?",                      # so do requirements alone
])
def test_a_question_not_fully_understood_or_already_answered_is_left_alone(query) -> None:
    f = pool_filter.read(query, REQS)
    if query in ("who has python and aws?",):
        assert f is not None  # read, and the engine's pool reader covers requirements alone
        return
    assert f is None or not f.answers


@pytest.mark.parametrize("query", [
    "is priya from naukri recommended?", "who has python or aws?", "why is rahul on hold?", "tell me about the shortlist",
    "shortlist candidates from naukri", "email the recommended candidates from naukri", "please reject the naukri candidates on hold", "Find more candidates on LinkedIn",
])
def test_other_questions_are_not_pool_filters(query) -> None:
    assert pool_filter.read(query, REQS) is None


def test_which_of_them_keeps_the_earlier_conditions() -> None:
    before = pool_filter.read("who is recommended?", REQS)
    now = pool_filter.read("which of them came from naukri?", REQS)
    assert [(c.kind, c.value) for c in pool_filter.combined(before, now).conditions] == [("lane", "1"), ("source", "naukri")]


def test_nothing_found_says_what_each_condition_matches_alone() -> None:
    f = pool_filter.read("who came from naukri and is on hold?", REQS)
    text = pool_filter.compose(f, pool_filter.Found([], 60, list(zip(f.conditions, (20, 2), strict=True)), 0))
    assert text == "None of the 60 candidates match what you asked (from Naukri; on hold).\nOn their own: from Naukri, 20; on hold, 2."


def test_people_already_here_are_not_a_request_to_source_more() -> None:
    new = QueryIntent.EXTERNAL_SOURCING
    assert routing.refine_intent(new, "shortlist everyone from naukri", has_candidate=False) == QueryIntent.ACTION_UPDATE_STAGE
    assert routing.refine_intent(new, "recommended naukri candidates who can start soonest", has_candidate=False) == QueryIntent.CANDIDATE_SEARCH
    assert routing.refine_intent(new, "Find more candidates on LinkedIn", has_candidate=False) == new


def test_a_part_the_record_cannot_answer_is_said_not_dropped() -> None:
    f = pool_filter.read("recommended naukri candidates who can start soonest", REQS)
    assert f.partly_read and not f.answers
    text = pool_filter.compose(f, pool_filter.Found([], 60, [], 0))
    assert text.startswith('I can\'t tell this part from the role\'s record: "can start soonest". For the rest:')


def test_years_are_not_looked_up_as_words() -> None:
    f = pool_filter.read("anyone with 5+ years of python on the shortlist?", REQS)
    assert f.partly_read and "5+" in f.leftover


def test_must_have_is_not_the_verb_have() -> None:
    assert criteria.read("which must-have is hardest to find") is None


def test_contact_details_are_a_question_not_a_request_to_write() -> None:
    assert routing.asks_for_contact_details("kiran bhatia contact number")
    assert not routing.asks_for_contact_details("contact Kiran Bhatia")


def test_ordinary_words_do_not_count_as_not_understood() -> None:
    assert pool_filter.read("list everyone on the shortlist with aws from uploads", REQS).answers
    assert pool_filter.read("which of them know kubernetes too?", REQS).leftover == ()


def test_interview_facts_about_a_person_come_from_the_record() -> None:
    detail = QueryIntent.CANDIDATE_DETAIL
    assert routing.refine_intent(detail, "who is interviewing Priya Sampleton?", has_candidate=True) == QueryIntent.SEARCH_QUESTION
    assert routing.refine_intent(detail, "Tell me about Priya Sampleton", has_candidate=True) == detail
    assert routing.refine_intent(QueryIntent.EVIDENCE_QUERY, "Has Kunal Thakur been interviewed?", has_candidate=True) == QueryIntent.SEARCH_QUESTION
    assert routing.refine_intent(QueryIntent.AD_HOC_CANDIDATE_QUERY, "whatsapp rohan gupta", has_candidate=True) == detail


def test_a_request_to_write_is_never_answered_as_a_question() -> None:
    sq = QueryIntent.SEARCH_QUESTION
    assert routing.refine_intent(sq, "Email Priya Sampleton about an interview", has_candidate=True) == QueryIntent.CANDIDATE_DETAIL
    assert routing.refine_intent(sq, "Message all the shortlisted candidates", has_candidate=False) == QueryIntent.CLARIFICATION
    assert routing.refine_intent(sq, "show me the job description text", has_candidate=False) == sq


def test_they_with_a_candidate_open_is_that_candidate() -> None:
    assert routing.about_selected("do they know kubernetes")
    assert not routing.about_selected("who are they recommending")
    assert not routing.about_selected("who knows kubernetes?")
