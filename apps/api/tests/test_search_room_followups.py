"""Follow-ups keep the conversation's subject (chat audit 1.1).

Before: only the reference resolver read history, so "and PostgreSQL?" after
"Who has Python?", or "what about Rahul?" after a question about Priya, had no
name and no subject and ended in "I'm not sure I understand".
"""

from __future__ import annotations

import json

import pytest

from tests.test_search_room_pool_questions import Recorder, _classify, room  # noqa: F401  (fixture)


def _rag(spans, conclusion):
    return json.dumps({
        "spans": [{"verbatim_text": s, "relevance_explanation": "", "supports_query": True} for s in spans],
        "conclusion": conclusion,
    })


_SYNTH = json.dumps({"text": "", "key_insight": None})


async def _turn(client, goal_id, content, conv=None):
    body = {"content": content}
    if conv:
        body["conversation_id"] = conv
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    msg = data["message"]
    text = "\n".join(
        b.get("content") or b.get("message") or b.get("conclusion") or "" for b in msg["blocks"]
    )
    return data["conversation_id"], msg, text


@pytest.mark.asyncio
async def test_a_new_subject_keeps_the_pool_question(client, room):  # noqa: F811
    goal_id, provider = room
    conv, _, _ = await _turn(client, goal_id, "Who has Python experience?")
    _, _, text = await _turn(client, goal_id, "and PostgreSQL?", conv)
    assert text.startswith("PostgreSQL is a must-have for this role.")
    assert provider.calls == []


@pytest.mark.asyncio
async def test_a_count_stays_a_count(client, room):  # noqa: F811
    goal_id, _ = room
    conv, _, _ = await _turn(client, goal_id, "How many candidates have Python?")
    _, _, text = await _turn(client, goal_id, "and postgres?", conv)
    assert text.startswith("2 of 4 show PostgreSQL in their resume.")


@pytest.mark.asyncio
async def test_a_person_after_a_pool_question_gets_that_subject(client, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {"LLMSynthesisResult": _SYNTH}
    conv, _, _ = await _turn(client, goal_id, "Who has Python experience?")
    _, msg, text = await _turn(client, goal_id, "what about rahul?", conv)
    assert "Rahul Verma (needs a question answered)" in text
    assert "partly shown: Python" in text
    assert msg["intent"] == "evaluation_explanation"


@pytest.mark.asyncio
async def test_a_person_after_a_mention_question_gets_their_resume_read(client, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {"DynamicRagResult": _rag([], "No mention.")}
    conv, _, _ = await _turn(client, goal_id, "Who knows Rust?")
    _, msg, text = await _turn(client, goal_id, "and Meera?", conv)
    assert "couldn't find anything in Meera Iyer's resume" in text
    assert provider.calls == ["DynamicRagResult"]


@pytest.mark.asyncio
async def test_the_same_question_about_someone_else(client, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {
        "ClassificationResult": _classify("evaluation_explanation", names=["Rahul Verma"]),
        "LLMSynthesisResult": _SYNTH,
    }
    conv, _, text = await _turn(client, goal_id, "Why is Rahul Verma not recommended?")
    assert text.startswith("Rahul Verma")
    provider.by_schema["ClassificationResult"] = _classify("evaluation_explanation", names=["Meera Iyer"])
    _, msg, text = await _turn(client, goal_id, "same for Meera Iyer", conv)
    assert text.startswith("Meera Iyer (not a match)")
    assert "Rahul" not in text


@pytest.mark.asyncio
async def test_a_new_subject_keeps_the_person(client, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {
        "ClassificationResult": _classify("ad_hoc_candidate_query", names=["Priya Sampleton"]),
        "DynamicRagResult": _rag(["Rust side projects (CLI tools)."], "Priya builds Rust CLI tools."),
    }
    conv, _, _ = await _turn(client, goal_id, "Does Priya Sampleton know Rust?")
    provider.by_schema["DynamicRagResult"] = _rag([], "Not mentioned.")
    _, msg, text = await _turn(client, goal_id, "and Java?", conv)
    assert "couldn't find anything in Priya Sampleton's resume" in text
    asked = [c for c in provider.calls if c == "DynamicRagResult"]
    assert len(asked) == 2


@pytest.mark.asyncio
async def test_a_follow_up_with_nothing_before_it_is_read_normally(client, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {"ClassificationResult": _classify("clarification")}
    _, msg, _ = await _turn(client, goal_id, "and Java?")
    assert msg["intent"] in ("clarification", "unsupported")


# ── 1.6: a clarification points somewhere ───────────────────────────────

@pytest.mark.asyncio
async def test_an_unclear_question_gets_the_nearest_answerable_one(client, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {"ClassificationResult": _classify("clarification")}
    _, msg, text = await _turn(client, goal_id, "pythonn skils??")
    assert msg["intent"] == "clarification"
    assert text.startswith("Did you mean who shows Python?")
    suggestions = msg["blocks"][0]["suggestions"]
    assert suggestions[0] == "Who shows Python?"
    assert "Tell me about Priya Sampleton" in suggestions
    assert "rephrase" not in text


@pytest.mark.asyncio
async def test_an_out_of_scope_question_says_what_the_twin_can_answer(client, room):  # noqa: F811
    goal_id, provider = room
    provider.by_schema = {"ClassificationResult": _classify("unsupported")}
    _, msg, text = await _turn(client, goal_id, "What's the weather in Pune tomorrow?")
    assert text.startswith("That's outside what I can see in this role.")
    assert "who shows Python" in text
    assert msg["blocks"][0]["suggestions"][:2] == ["Who shows Python?", "Who are the strongest candidates?"]


# ── 1.3: the stream says what the Twin is doing ─────────────────────────

@pytest.mark.asyncio
async def test_progress_is_streamed_before_the_answer(client, room):  # noqa: F811
    goal_id, _ = room
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream", json={"content": "Who has Python?"})
    events = [line[len("event: "):] for line in r.text.splitlines() if line.startswith("event: ")]
    assert events[0] == "message.started"
    assert events[1] == "message.progress"
    progress = [json.loads(line[len("data: "):])["text"] for i, line in enumerate(r.text.splitlines())
                if line.startswith("data: ") and r.text.splitlines()[i - 1] == "event: message.progress"]
    assert "Reading 4 candidates' evaluations…" in progress
    first_block = events.index("message.block.created")
    assert all(e == "message.progress" for e in events[1:first_block])
    assert events[-1] == "message.completed"
