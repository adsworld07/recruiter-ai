"""The step that works out what a recruiter asked never reached Gemini: its
answer format held an open dictionary, which the client refuses. The error was
swallowed, so every question the keyword rules missed got "I didn't quite
follow that" or a generic summary. Found by the chat eval, 2026-12-15."""

from __future__ import annotations

import importlib
import json
import pkgutil
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import BaseModel

import recruiter_ai
from tests.test_recruiter_control import _seed
from tests.test_search_room_pool_questions import _ask, room  # noqa: F401  (fixture)
from recruiter_ai.twin.search_room import engine, routing
from recruiter_ai.twin.search_room.classifier import ClassificationResult, ClassifiedQuery, QueryIntent, llm_classify


def answer_formats() -> dict[str, type[BaseModel]]:
    """Every model class named in a `complete_structured(... response_model=X)` call."""
    root = Path(recruiter_ai.__file__).parent
    names = set()
    for p in root.rglob("*.py"):
        for call in re.findall(r"complete_structured\((.*?)\n\s*\)", p.read_text(), re.S):
            names |= set(re.findall(r"response_model=([A-Z]\w+)", call))
    found = {}
    for m in pkgutil.walk_packages(recruiter_ai.__path__, "recruiter_ai."):
        mod = importlib.import_module(m.name)
        found |= {n: getattr(mod, n) for n in names if isinstance(getattr(mod, n, None), type)}
    assert names and names == set(found), names - set(found)
    return found


def test_gemini_accepts_every_answer_format_we_send() -> None:
    """Checked with the real client's own conversion, which runs before any request."""
    from google import genai
    from google.genai import _transformers

    client = genai.Client(api_key="not-a-key")
    refused = {}
    for name, model in answer_formats().items():
        try:
            _transformers.t_schema(client._api_client, model.model_json_schema())
        except Exception as exc:
            refused[name] = str(exc)
    assert refused == {}


async def test_a_state_asked_for_survives_the_format() -> None:
    out = ClassificationResult.model_validate_json(json.dumps(
        {"intent": "candidate_search", "characteristic_states": [{"name": "Python", "state": "supported"}]}))
    llm = SimpleNamespace(complete_structured=AsyncMock(return_value=SimpleNamespace(output=out)))
    got = await llm_classify("strong evidence for Python", llm)
    assert got.intent == QueryIntent.CANDIDATE_SEARCH and got.characteristic_states == {"Python": "supported"}


def test_the_model_is_told_every_kind_of_request() -> None:
    from recruiter_ai.twin.search_room.classifier import CLASSIFY_SYSTEM_PROMPT

    assert [i.value for i in QueryIntent if f"- {i.value}:" not in CLASSIFY_SYSTEM_PROMPT] == []


@pytest.mark.parametrize("text", [
    "I have successfully recorded the note 'strong system design answers' for Kunal Thakur.",
    "I've sent them a rejection.", "I just added that to their profile.", "I emailed Priya.", "I will now schedule the interview.",
])
def test_the_twin_never_claims_to_have_done_something(text) -> None:
    assert engine._prose_ok(text, []) is False


def test_facts_about_decisions_are_still_said() -> None:
    assert engine._prose_ok("Kunal was shortlisted by Robin. I found Python in two places.", []) is True


@pytest.mark.parametrize(("query", "note"), [
    ("Add a note to Kunal Thakur: strong system design answers", "strong system design answers"),
    ("note for Kunal Thakur - call after 6pm", "call after 6pm"),
    ("add a note that Kunal Thakur prefers remote", "Kunal Thakur prefers remote"),
    ("Add a note to Kunal Thakur", None),
])
def test_what_the_note_says_is_the_recruiters_own_words(query, note) -> None:
    assert routing.note_text(query) == note


def test_a_note_request_about_someone_is_always_a_note() -> None:
    assert routing.refine_intent(QueryIntent.CANDIDATE_DETAIL, "Add a note to Kunal: great", has_candidate=True) == QueryIntent.ACTION_ADD_NOTE
    assert routing.refine_intent(QueryIntent.CANDIDATE_DETAIL, "What notes are on Kunal?", has_candidate=True) == QueryIntent.CANDIDATE_DETAIL


def test_sending_a_rejection_to_a_full_name_is_a_contact_request() -> None:
    assert routing.asks_to_contact("send kunal thakur a rejection")


async def test_a_confirmed_note_is_kept_on_the_candidate(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, "twinnote")
    url = f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/actions/execute"
    body = {"candidate_id": str(uuid4()), "application_id": str(s["app_id"]), "action_type": "add_note"}
    res = await client.post(url, json={**body, "action_payload": {"note": "Call after 6pm"}})
    assert res.status_code == 200 and res.json()["status"] == "recorded"
    [n] = (await client.get(f"/v1/applications/{s['app_id']}/notes")).json()
    assert n["body"] == "Call after 6pm" and n["kind"] == "note"
    assert (await client.post(url, json={**body, "action_payload": {"note": "  "}})).status_code == 422


def test_people_are_kept_in_the_order_they_were_named() -> None:
    """"Compare Priya and Rahul", then "why is the first one stronger?" answered
    about Rahul, because the comparison listed them in search order."""
    from recruiter_ai.twin.search_room.references import Candidate, resolve

    people = [Candidate("r", "Rahul Verma"), Candidate("p", "Priya Sampleton"), Candidate("a", "Anantha Krishnan")]
    assert resolve("Compare Priya Sampleton and Rahul Verma", people).candidate_ids == ["p", "r"]
    assert resolve("Compare priya and Anantha Krishnan", people).candidate_ids == ["p", "a"]


def _reads_as(monkeypatch, **reading) -> None:
    monkeypatch.setattr(engine, "classify_query", AsyncMock(return_value=ClassifiedQuery(**reading)))


@pytest.mark.parametrize("reading", [
    {"characteristic_states": {"Rust": "supported"}, "characteristic_references": ["Rust"]},
    {"characteristic_states": {"Rust": "supported"}},
    {"stage": "on hold"},
])
async def test_a_search_that_matches_no_one_never_says_the_search_is_empty(client, room, monkeypatch, reading) -> None:  # noqa: F811
    _reads_as(monkeypatch, intent=QueryIntent.CANDIDATE_SEARCH, **reading)
    _, said = await _ask(client, room[0], "folks into rust lately")
    assert "No candidates have been added" not in said and said


async def test_who_is_missing_something_includes_those_never_shown_to_have_it(client, room, monkeypatch) -> None:  # noqa: F811
    _reads_as(monkeypatch, intent=QueryIntent.CANDIDATE_SEARCH, characteristic_states={"PostgreSQL": "contradicted"})
    _, said = await _ask(client, room[0], "folks missing PostgreSQL")
    assert "Not established (the resume doesn't say): 1: Rahul Verma" in said


def test_a_question_about_a_requirement_uses_the_judgment_already_on_record() -> None:
    """Otherwise "How is Ishaan's Python?" searched the resume again and said
    nothing was there, while the requirement had been judged."""
    reqs = ["Python", "PostgreSQL"]
    ask = QueryIntent.AD_HOC_CANDIDATE_QUERY
    assert routing.prefer_the_record(ask, ["Python"], reqs) == QueryIntent.EVALUATION_EXPLANATION
    assert routing.prefer_the_record(ask, ["Python", "machine learning"], reqs) == ask
    assert routing.prefer_the_record(ask, [], reqs) == ask
    assert routing.prefer_the_record(QueryIntent.RESUME_QUERY, ["Python"], reqs) == QueryIntent.RESUME_QUERY


def test_a_request_to_contact_people_is_never_outside_what_twin_is_for() -> None:
    assert routing.refine_intent(QueryIntent.UNSUPPORTED, "Message all the shortlisted candidates", has_candidate=False) == QueryIntent.CLARIFICATION
    assert routing.refine_intent(QueryIntent.UNSUPPORTED, "what is the weather", has_candidate=False) == QueryIntent.UNSUPPORTED


def test_contacting_someone_already_in_the_search_is_never_a_hunt_for_new_people() -> None:
    sourcing = QueryIntent.EXTERNAL_SOURCING
    assert routing.refine_intent(sourcing, "whatsapp rohan gupta", has_candidate=True) == QueryIntent.CANDIDATE_DETAIL
    assert routing.refine_intent(sourcing, "reach out to new people on LinkedIn", has_candidate=False) == sourcing


@pytest.mark.parametrize("query", ["How is Asha's Python?", "how is asha’s python", "Asha's notes"])
def test_a_first_name_with_an_apostrophe_is_still_that_person(query) -> None:
    """Seen live: "I couldn't find a candidate named Asha", offering Asha Verma."""
    from recruiter_ai.twin.search_room.references import Candidate, resolve

    people = [Candidate("a", "Asha Verma"), Candidate("b", "Ben D'Souza")]
    assert resolve(query, people).candidate_ids == ["a"]
    assert resolve("How is D'Souza's Python?", people).candidate_ids == ["b"]


@pytest.mark.parametrize("query", ["Who is missing PostgreSQL?", "which candidates lack PostgreSQL", "anyone without PostgreSQL?"])
async def test_who_is_missing_a_skill_is_read_without_the_model(client, room, query) -> None:  # noqa: F811
    """Seen live: answered with the strongest people, all of whom have it."""
    _, said = await _ask(client, room[0], query)
    assert room[1].calls == [] and "Not established (the resume doesn't say): 1: Rahul Verma" in said


def test_missing_feedback_is_not_a_skill() -> None:
    from recruiter_ai.twin.search_room import criteria

    assert criteria.read("who is missing feedback?") is None


async def test_a_question_the_model_could_not_read_says_so_rather_than_blaming_the_recruiter(client, room, monkeypatch) -> None:  # noqa: F811
    """Seen in the partner-ready walk: with the AI service busy, Ask replied
    "I didn't quite follow that", as if the question were at fault."""
    _reads_as(monkeypatch, intent=QueryIntent.CLARIFICATION, confidence=0.5, failed=True)
    _, said = await _ask(client, room[0], "write two lines for the hiring manager about the pipeline")
    assert "busy or slow" in said and "didn't quite follow" not in said
    assert "I answer from this role's record" in said  # what can still be asked, without the model
