"""F-01: the Twin never says what someone said in an interview unless an
interviewer wrote it down. A transcript it has not read is named as unread, and
resume evidence is never presented as interview evidence."""

from __future__ import annotations

import pytest

from tests.test_candidate_journey import INTERVIEW, approve, ask, future_slots, seed
from recruiter_ai.twin.search_room import journey

TRANSCRIPT = b"WEBVTT\n\n00:01 --> 00:05\nAsha: No, I have never run Kafka myself.\n"


@pytest.mark.parametrize("question", [
    "What did Asha say about Kafka in the interview?",
    "Did Asha run Kafka themselves according to the interview?",
    "Summarise Asha's interview transcript",
    "What does the transcript say about Kafka?",
    "How did Asha's interview go?",
    "Did Asha mention Python during the technical interview?",
    "What came up in Asha's interview notes?",
    "Tell me what Asha told the interviewer about Kafka",
])
def test_questions_about_what_was_said_go_to_the_record(question) -> None:
    q = journey.match(question)
    assert q is not None and q.kind in {"interview_record", "feedback_summary"}


@pytest.mark.parametrize("question", [
    "What should I ask Asha in the interview?",
    "Suggest interview questions for Asha",
    "Who should I interview first?",
    "Does Asha know Kafka?",
    "Schedule an interview with Asha tomorrow",
])
def test_other_questions_are_not_captured(question) -> None:
    q = journey.match(question)
    assert q is None or q.kind != "interview_record"


async def test_no_interview_is_said_plainly(client, session_factory) -> None:
    s = await seed(client, session_factory, "ic1")
    text, msg = await ask(client, s["goal_id"], "What did Asha say about Kafka in the interview?")
    assert msg["intent"] == "journey"
    assert "no interview" in text.lower() and "Asha Testcase" in text


async def test_an_unread_transcript_is_named_as_unread(client, session_factory) -> None:
    s = await seed(client, session_factory, "ic2")
    up = await client.post(f"/v1/applications/{s['app_id']}/notes/upload", files={"file": ("call.vtt", TRANSCRIPT, "text/vtt")})
    assert up.status_code == 201
    for question in ("What did Asha say about Kafka in the interview?", "Summarise Asha's interview transcript"):
        text, msg = await ask(client, s["goal_id"], question)
        assert msg["intent"] == "journey"
        assert "haven't read" in text and "transcript" in text
        assert "never run Kafka" not in text


async def test_only_what_interviewers_wrote_is_reported(client, session_factory) -> None:
    s = await seed(client, session_factory, "ic3")
    await client.post(f"/v1/applications/{s['app_id']}/feedback", json={
        "interviewer_name": "Ana", "interview_type": "Technical", "recommendation": "recommend", "submit": True,
        "strengths": "Clear on API design.", "concerns": "Has not operated Kafka in production."})
    text, _ = await ask(client, s["goal_id"], "What did Asha say about Kafka in the interview?")
    assert "Ana" in text and "Has not operated Kafka in production." in text
    text, _ = await ask(client, s["goal_id"], "Did Asha mention Terraform during the interview?")
    assert "Terraform" in text and "does not mention" in text


async def test_an_interview_still_to_come_has_nothing_to_report(client, session_factory) -> None:
    s = await seed(client, session_factory, "ic4")
    iv = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()["interview"]
    res = await client.post(f"/v1/interviews/{iv['id']}/confirm", json={"slot_start": iv["slots"][0]["start"]})
    assert res.status_code == 200
    text, _ = await ask(client, s["goal_id"], "How did Asha's interview go?")
    assert "hasn't happened yet" in text


async def test_a_transcript_that_was_read_is_quoted_word_for_word(client, session_factory) -> None:
    from tests.test_interview_brief import GOOD, TALK, Model, run, uploaded
    from tests.test_interview_brief import ask as ask_brief

    s = await seed(client, session_factory, "ic5")
    note = await uploaded(client, s)
    await ask_brief(client, note)
    await run(session_factory, note, Model(GOOD))
    text, _ = await ask(client, s["goal_id"], "What did Asha say about Python in the interview?")
    assert "“I built the billing service in Python”" in text and "haven't read" not in text
    # Something the brief doesn't cover is not answered with a guess.
    text, _ = await ask(client, s["goal_id"], "What did Asha say about Kafka in the interview?")
    assert "billing" not in text and "nothing I can quote about Kafka" in text
    # Edited since: the quotes may no longer be there.
    res = await client.patch(f"/v1/notes/{note['id']}", json={"title": "t", "body": TALK.replace("three years", "two years")})
    assert res.status_code == 200
    text, _ = await ask(client, s["goal_id"], "What did Asha say about Python in the interview?")
    assert "billing" not in text and "haven't read" in text


async def test_the_whole_panel_is_named(client, session_factory) -> None:
    s = await seed(client, session_factory, "ic6")
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews", json={
        **INTERVIEW, "slots": future_slots(), "panel": [{"name": "Priya Panel", "email": "priya@example.com"}]})
    assert res.status_code == 201, res.text
    iv = res.json()["interview"]
    assert (await approve(client, res.json()["invitation"])).status_code == 200
    text, _ = await ask(client, s["goal_id"], "Who is waiting for interview confirmation?")
    assert f"{INTERVIEW['interviewer_name']} and Priya Panel" in text
    assert (await client.post(f"/v1/interviews/{iv['id']}/confirm", json={"slot_start": iv["slots"][0]["start"]})).status_code == 200
    text, _ = await ask(client, s["goal_id"], "What upcoming interviews are there?")
    assert f"{INTERVIEW['interviewer_name']} and Priya Panel" in text
