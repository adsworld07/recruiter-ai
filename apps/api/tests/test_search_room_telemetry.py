"""Every chat turn records how it was answered (chat audit 2.3).

Before: nothing said which questions went to the model, how often model prose
was dropped and why, or how long a turn took, so the chat could not be
measured on real searches.
"""

from __future__ import annotations

import json
import logging
import uuid

import pytest

from tests.test_search_room_pool_questions import Recorder, _classify, room  # noqa: F401  (fixture)


async def _turn_record(client, session_factory, goal_id, content):
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": content})
    assert r.status_code == 200, r.text
    from recruiter_ai.domain.models.search_room import TwinMessage

    async with session_factory() as s:
        msg = await s.get(TwinMessage, uuid.UUID(r.json()["message"]["id"]))
    return msg.tool_calls["turn"]


@pytest.mark.asyncio
async def test_a_pool_question_is_read_without_the_model(client, session_factory, room):  # noqa: F811
    goal_id, _ = room
    turn = await _turn_record(client, session_factory, goal_id, "Who has Python experience?")
    assert turn["route"] == "pool_reader"
    assert turn["intent"] == "candidate_search"
    assert turn["llm_calls"] == 0
    assert turn["clarification"] is False and turn["fallback"] is False
    assert isinstance(turn["latency_ms"], int)


@pytest.mark.asyncio
async def test_a_keyword_question(client, session_factory, room):  # noqa: F811
    goal_id, _ = room
    turn = await _turn_record(client, session_factory, goal_id, "How many candidates applied?")
    assert turn["route"] == "keyword"
    assert turn["intent"] == "statistical_query"
    assert turn["llm_calls"] == 0


@pytest.mark.asyncio
async def test_model_calls_and_dropped_prose_are_counted(client, session_factory, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {
        "ClassificationResult": _classify("evaluation_explanation", names=["Meera Iyer"]),
        # PostgreSQL is shown for Meera: calling it missing is never displayed.
        "LLMSynthesisResult": json.dumps({"text": "Meera is missing PostgreSQL.", "key_insight": None}),
    }
    turn = await _turn_record(client, session_factory, goal_id, "Is Meera Iyer a fit for this?")
    assert turn["route"] == "model"
    assert turn["intent"] == "evaluation_explanation"
    assert turn["llm_calls"] == 2
    assert turn["llm_tasks"] == ["ClassificationResult", "LLMSynthesisResult"]
    assert turn["prose_checked"] == 1
    assert turn["prose_dropped"] == [{"where": "explanation", "kept": False, "reason": "calls_missing"}]


@pytest.mark.asyncio
async def test_a_failed_classifier_is_a_fallback(client, session_factory, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {}  # every model call fails
    turn = await _turn_record(client, session_factory, goal_id, "hmm, thoughts on where we are")
    assert turn["route"] == "model"
    assert turn["classifier_failed"] is True and turn["fallback"] is True
    assert turn["clarification"] is True
    assert turn["llm_failed_calls"] == 1


@pytest.mark.asyncio
async def test_a_follow_up_is_one_turn(client, session_factory, room):  # noqa: F811
    goal_id, provider = room
    url = f"/v1/hiring-goals/{goal_id}/search-room/twin/chat"
    r = await client.post(url, json={"content": "Who has Python experience?"})
    r = await client.post(url, json={"content": "and PostgreSQL?", "conversation_id": r.json()["conversation_id"]})
    from recruiter_ai.domain.models.search_room import TwinMessage

    async with session_factory() as s:
        turn = (await s.get(TwinMessage, uuid.UUID(r.json()["message"]["id"]))).tool_calls["turn"]
    assert turn["route"] == "followup"
    assert provider.calls == []


@pytest.mark.asyncio
async def test_each_turn_is_logged_without_the_question(client, room, caplog):  # noqa: F811
    goal_id, _ = room
    with caplog.at_level(logging.INFO, logger="recruiter_ai.search_room.turn"):
        await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "Who knows Rust?"})
    lines = [r.getMessage() for r in caplog.records if r.name == "recruiter_ai.search_room.turn"]
    assert len(lines) == 1
    record = json.loads(lines[0].removeprefix("search_room.turn "))
    assert record["route"] == "pool_reader" and record["conversation_id"]
    # The record holds no question, name or resume text.
    assert "Rust" not in lines[0] and "Priya" not in lines[0]


def test_outside_a_turn_nothing_is_collected() -> None:
    from recruiter_ai.llm import observe
    from recruiter_ai.twin.search_room import telemetry

    assert telemetry.current() is None
    telemetry.route("keyword")
    telemetry.prose("x", False, "y")
    observe.report({"task": "t"})  # no sink: dropped, never raised
    assert telemetry.current() is None
