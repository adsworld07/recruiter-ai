"""The Search Room Twin says only what the record says (recruiter simulation).

Found live: asked "who are my strongest candidates?", the Twin named a
candidate "strong across all three" whose two must-haves were only partly
shown, while the one candidate with every must-have shown came later. Plain
requests about a named person ("Summarise Priya", "Reject Rahul and email him")
were answered with "I'm not sure I understand".
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from recruiter_ai.twin.search_room import ranking, routing
from recruiter_ai.twin.search_room.classifier import ClassifiedQuery, QueryIntent
from recruiter_ai.twin.search_room.tools import CandidateEvaluationResult, CandidateInfo, CandidateSearchResult, JudgmentInfo


def _ev(
    name: str, lane: str | None, states: dict[str, str], *, preferred: dict[str, str] | None = None
) -> CandidateEvaluationResult:
    judgments = [
        JudgmentInfo(requirement_name=r, requirement_id=str(uuid4()), state=s, reason="", importance="must_have")
        for r, s in states.items()
    ] + [
        JudgmentInfo(requirement_name=r, requirement_id=str(uuid4()), state=s, reason="", importance="preferred")
        for r, s in (preferred or {}).items()
    ]
    return CandidateEvaluationResult(
        candidate_name=name,
        candidate_id=str(uuid4()),
        application_id=str(uuid4()),
        hiring_goal_id=str(uuid4()),
        judgments=judgments,
        lane=lane,
        core_met=sum(1 for s in states.values() if s == "supported"),
        core_total=len(states),
    )


PRIYA = _ev(
    "Priya Synthetic", "1", {"Python": "supported", "PostgreSQL": "supported"}, preferred={"Kubernetes": "adjacent"}
)
MEERA = _ev(
    "Meera Synthetic",
    "2",
    {"Python": "partially_supported", "PostgreSQL": "partially_supported"},
    preferred={"Kubernetes": "supported"},
)
KIRAN = _ev("Kiran Synthetic", "3", {"Python": "partially_supported", "PostgreSQL": "contradicted"})
ARJUN = _ev("Arjun Synthetic", "2", {"Python": "partially_supported", "PostgreSQL": "supported"})


def test_partly_shown_is_never_reported_as_shown() -> None:
    assert ranking.evidence_label("partially_supported") == "partly shown"
    assert ranking.evidence_label("adjacent") == "partly shown"
    assert ranking.evidence_label("supported") == "shown"
    assert ranking.evidence_label("contradicted") == "contradicted"
    assert ranking.evidence_label(None) == "not established"
    line = ranking.describe(MEERA)
    assert "partly shown: Python, PostgreSQL" in line
    assert "shown: Python" not in line.replace("partly shown: Python", "")


def test_strongest_follows_the_record_not_a_preferred_extra() -> None:
    ordered = ranking.rank([MEERA, KIRAN, ARJUN, PRIYA])
    assert [e.candidate_name for e in ordered] == [
        "Priya Synthetic",
        "Arjun Synthetic",
        "Meera Synthetic",
        "Kiran Synthetic",
    ]
    text = ranking.compose_ranking([MEERA, KIRAN, ARJUN, PRIYA], total=4)
    assert text.splitlines()[0] == "1 of 4 is a strong match."
    assert text.splitlines()[2].startswith("1. Priya Synthetic (a strong match)")
    assert "3. Meera Synthetic (needs a question answered). Must-haves partly shown: Python, PostgreSQL." in text


async def test_candidate_search_handler_ranks_without_the_model(monkeypatch) -> None:
    from recruiter_ai.twin.search_room import engine

    evs = {e.application_id: e for e in (MEERA, KIRAN, ARJUN, PRIYA)}

    async def fake_search(repo, goal_id, **kw):
        return CandidateSearchResult(
            candidates=[
                CandidateInfo(candidate_id=e.candidate_id, application_id=e.application_id, name=e.candidate_name)
                for e in evs.values()
            ],
            total=len(evs),
        )

    async def fake_eval(repo, goal_id, app_id):
        return evs[str(app_id)]

    async def fake_pool(repo, goal_id):
        return list(evs.values())

    async def nothing_else(repo, ids):  # no database here
        return {}

    monkeypatch.setattr(engine.journey, "on_record", nothing_else)
    monkeypatch.setattr(engine, "search_candidates", fake_search)
    monkeypatch.setattr(engine, "get_candidate_evaluation", fake_eval)
    monkeypatch.setattr(engine, "load_pool", fake_pool)
    blocks, _ = await engine._handle_candidate_search(
        None,
        uuid4(),
        ClassifiedQuery(intent=QueryIntent.CANDIDATE_SEARCH),
        None,
        "Who are my strongest candidates and why?",
    )
    text = blocks[0].content
    assert "1. Priya Synthetic" in text and "2. Arjun Synthetic" in text
    cards = blocks[1].candidates
    assert cards[0].name == "Priya Synthetic"
    meera = next(c for c in cards if c.name == "Meera Synthetic")
    assert {a["label"] for a in meera.assessments} == {"partly shown"}
    assert meera.core_met == 0  # a partly shown must-have is not "met"


def test_a_model_line_that_overstates_is_dropped() -> None:
    from recruiter_ai.twin.search_room.engine import _consistent_with

    pair = [(None, MEERA)]
    assert not _consistent_with("Meera is strong on every must-have.", pair)
    assert _consistent_with("Meera's Kubernetes experience is the clearest of the group.", pair)
    assert _consistent_with("Priya is strong.", [(None, PRIYA)])


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Summarise Priya in one line.", QueryIntent.CANDIDATE_DETAIL),
        ("Reject Rahul and email him that he is not a fit.", QueryIntent.ACTION_UPDATE_STAGE),
        ("put meera on hold", QueryIntent.ACTION_UPDATE_STAGE),
        ("advance priya", QueryIntent.ACTION_UPDATE_STAGE),
        ("tell me about arjun", QueryIntent.CANDIDATE_DETAIL),
        ("Why is Kiran not progressing?", QueryIntent.CANDIDATE_DETAIL),
        ("should we reject kiran?", QueryIntent.CANDIDATE_DETAIL),
    ],
)
def test_requests_about_a_named_candidate_are_never_left_unanswered(query, expected) -> None:
    assert routing.refine_intent(QueryIntent.CLARIFICATION, query, has_candidate=True) == expected
    assert routing.refine_intent(QueryIntent.UNSUPPORTED, query, has_candidate=True) == expected


def test_routing_never_overrides_a_confident_intent_or_invents_a_candidate() -> None:
    assert routing.refine_intent(QueryIntent.CANDIDATE_COMPARISON, "reject priya", has_candidate=True) == QueryIntent.CANDIDATE_COMPARISON
    assert (
        routing.refine_intent(QueryIntent.CLARIFICATION, "reject him", has_candidate=False) == QueryIntent.CLARIFICATION
    )


def test_contact_requests_are_recognised() -> None:
    assert routing.asks_to_contact("Reject Rahul and email him that he is not a fit.")
    assert routing.asks_to_contact("let her know we're moving forward")
    assert not routing.asks_to_contact("Who has the strongest PostgreSQL evidence?")
    assert "don't contact candidates on my own" in routing.CONTACT_NOTE


def test_a_recruiters_own_decision_is_named_as_theirs() -> None:
    shortlisted = PRIYA.model_copy(update={"decided_by": "recruiter"})
    assert ranking.describe(shortlisted).startswith("Priya Synthetic (shortlisted by you).")
    assert ranking.describe(PRIYA).startswith("Priya Synthetic (a strong match).")


async def test_candidate_detail_and_evidence_answers_do_not_crash(monkeypatch) -> None:
    """Found live: both handlers read a field the classifier never sets, so
    "Summarise Priya" and "show the evidence for Priya" always errored."""
    from recruiter_ai.twin.search_room import engine
    from recruiter_ai.twin.search_room.tools import EvidenceInfo

    verified = EvidenceInfo(id=str(uuid4()), verbatim_text="Built FastAPI services", state="supported",
                            source_type="resume", verified=True)
    ev = PRIYA.model_copy(update={"judgments": [
        PRIYA.judgments[0].model_copy(update={"evidence": [verified]}), *PRIYA.judgments[1:]
    ]})
    info = CandidateInfo(candidate_id=ev.candidate_id, application_id=ev.application_id, name=ev.candidate_name)

    async def fake_search(repo, goal_id, **kw):
        return CandidateSearchResult(candidates=[info], total=1)

    async def fake_eval(repo, goal_id, app_id):
        return ev

    async def fake_evidence(repo, app_id, **kw):
        return [verified]

    async def no_model(*a, **k):
        raise RuntimeError("model unavailable")

    async def nothing_else(repo, ids):  # no database here
        return {}

    monkeypatch.setattr(engine.journey, "on_record", nothing_else)
    monkeypatch.setattr(engine, "search_candidates", fake_search)
    monkeypatch.setattr(engine, "get_candidate_evaluation", fake_eval)
    monkeypatch.setattr(engine, "get_candidate_evidence", fake_evidence)
    monkeypatch.setattr(engine, "_synthesize", no_model)
    q = ClassifiedQuery(intent=QueryIntent.CANDIDATE_DETAIL, candidate_names=["Priya Synthetic"],
                        candidate_ids=[__import__("uuid").UUID(ev.candidate_id)])
    blocks, _ = await engine._handle_evaluation_explanation(None, uuid4(), q, None, "Summarise Priya in one line.")
    assert blocks[0].content.startswith("Priya Synthetic (a strong match).")  # stands without the model
    assert any(getattr(b, "type", "") == "evidence" for b in blocks)
    repo = SimpleNamespace(get_hiring_goal=AsyncMock(), current_requirements=AsyncMock(return_value=[]))
    blocks, _ = await engine._handle_evidence_query(repo, uuid4(), q, None, "Show me Priya's evidence")
    assert any(getattr(b, "type", "") == "evidence" for b in blocks)


def test_a_question_about_a_decision_is_never_an_instruction() -> None:
    """Found live: "Why is Kiran not progressing?" produced a reject card."""
    q = "Why is Kiran not progressing?"
    assert routing.refine_intent(QueryIntent.ACTION_UPDATE_STAGE, q, has_candidate=True) == QueryIntent.EVALUATION_EXPLANATION
    assert routing.refine_intent(QueryIntent.ACTION_UPDATE_STAGE, "Reject Kiran", has_candidate=True) == QueryIntent.ACTION_UPDATE_STAGE


def test_a_recruiters_reason_is_said_as_hers() -> None:
    """Simulation 2026-12-20: her shortlist reason "Client said high-volume e-commerce is close enough" was shown
    alone under the candidate, where it read as the client's words."""
    from types import SimpleNamespace as NS

    from recruiter_ai.twin.search_room.tools import _decision_summary

    hers = NS(reason="Client said high-volume e-commerce is close enough.", created_by="recruiter:7")
    assert _decision_summary(hers) == "Your reason when you decided: “Client said high-volume e-commerce is close enough.”"
    twins = NS(reason="Read against the requirements.", created_by="twin")
    assert _decision_summary(twins) == "Read against the requirements."
    assert _decision_summary(None) is None
