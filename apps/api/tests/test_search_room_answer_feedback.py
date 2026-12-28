""""Helpful" / "Something's wrong" on each Twin answer (chat audit 2.2).

The rating is stored on the answer; "Something's wrong" also files a "Report
a problem" report linked to it, so the team sees it where it reads every other
report, and erasure scrubs the reason like any other report.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from tests.test_search_room_pool_questions import room  # noqa: F401  (fixture)


async def _answer(client, goal_id):
    url = f"/v1/hiring-goals/{goal_id}/search-room/twin/chat"
    r = await client.post(url, json={"content": "Who has Python experience?"})
    assert r.status_code == 200, r.text
    return r.json()


def _url(goal_id, message_id):
    return f"/v1/hiring-goals/{goal_id}/search-room/twin/messages/{message_id}/feedback"


@pytest.mark.asyncio
async def test_helpful_is_stored_on_the_answer(client, session_factory, room):  # noqa: F811
    from recruiter_ai.domain.models.search_room import TwinMessage
    from recruiter_ai.domain.models.user import PilotFeedback

    goal_id, _ = room
    data = await _answer(client, goal_id)
    msg_id = data["message"]["id"]
    assert data["message"]["feedback_rating"] is None
    r = await client.post(_url(goal_id, msg_id), json={"rating": "helpful"})
    assert r.status_code == 200, r.text
    assert r.json()["rating"] == "helpful"
    async with session_factory() as s:
        msg = await s.get(TwinMessage, uuid.UUID(msg_id))
        assert msg.feedback_rating == "helpful" and msg.feedback_at is not None
        assert (await s.execute(select(PilotFeedback).where(PilotFeedback.twin_message_id == msg.id))).first() is None
    # The rating comes back with the conversation.
    r = await client.get(f"/v1/search-room/twin/conversations/{data['conversation_id']}")
    assert [m["feedback_rating"] for m in r.json()["messages"]] == [None, "helpful"]


@pytest.mark.asyncio
async def test_something_wrong_files_a_linked_report(client, session_factory, room):  # noqa: F811
    from recruiter_ai.domain.models.user import PilotFeedback

    goal_id, _ = room
    msg_id = (await _answer(client, goal_id))["message"]["id"]
    r = await client.post(_url(goal_id, msg_id), json={"rating": "wrong", "reason": "Priya does not know Python"})
    assert r.status_code == 200, r.text
    assert "report_id" in r.json()
    async with session_factory() as s:
        report = (await s.execute(
            select(PilotFeedback).where(PilotFeedback.twin_message_id == uuid.UUID(msg_id))
        )).scalar_one()
    assert "Reason: Priya does not know Python" in report.message
    assert report.page_path == f"/goals/{goal_id}"


@pytest.mark.asyncio
async def test_a_rating_can_be_taken_back(client, session_factory, room):  # noqa: F811
    from recruiter_ai.domain.models.search_room import TwinMessage

    goal_id, _ = room
    msg_id = (await _answer(client, goal_id))["message"]["id"]
    await client.post(_url(goal_id, msg_id), json={"rating": "helpful"})
    r = await client.post(_url(goal_id, msg_id), json={"rating": None})
    assert r.status_code == 200
    async with session_factory() as s:
        msg = await s.get(TwinMessage, uuid.UUID(msg_id))
        assert msg.feedback_rating is None and msg.feedback_at is None


@pytest.mark.asyncio
async def test_only_the_twins_answers_in_your_own_conversation(client, session_factory, room):  # noqa: F811
    from recruiter_ai.domain.models.search_room import TwinConversation, TwinMessage

    goal_id, _ = room
    data = await _answer(client, goal_id)
    async with session_factory() as s:
        mine = (await s.execute(
            select(TwinMessage).where(TwinMessage.conversation_id == uuid.UUID(data["conversation_id"]))
        )).scalars().all()
        question = next(m for m in mine if m.role == "user")
        conv = await s.get(TwinConversation, uuid.UUID(data["conversation_id"]))
        # Someone else's conversation in the same workspace.
        from recruiter_ai.domain.models.user import User

        other = User(id=uuid.uuid4(), email=f"o{uuid.uuid4().hex[:6]}@ex.example", password_hash="h", name="O")
        s.add(other)
        await s.flush()
        theirs = TwinConversation(organization_id=conv.organization_id, hiring_goal_id=goal_id, user_id=other.id)
        s.add(theirs)
        await s.flush()
        their_answer = TwinMessage(organization_id=conv.organization_id, conversation_id=theirs.id, role="assistant",
                                   content="x", message_type="text")
        s.add(their_answer)
        await s.commit()
    assert (await client.post(_url(goal_id, question.id), json={"rating": "helpful"})).status_code == 404
    assert (await client.post(_url(goal_id, their_answer.id), json={"rating": "helpful"})).status_code == 404
    assert (await client.post(_url(goal_id, uuid.uuid4()), json={"rating": "helpful"})).status_code == 404
    assert (await client.post(_url(goal_id, data["message"]["id"]), json={"rating": "great"})).status_code == 422


@pytest.mark.asyncio
async def test_erasure_scrubs_the_reason(client, session_factory, room):  # noqa: F811
    from recruiter_ai.domain.models.candidate import Candidate
    from recruiter_ai.domain.models.user import PilotFeedback

    goal_id, _ = room
    data = await _answer(client, goal_id)
    msg_id = data["message"]["id"]
    await client.post(_url(goal_id, msg_id), json={"rating": "wrong", "reason": "Rahul Verma is listed twice"})
    from recruiter_ai.domain.models.search_room import TwinConversation

    async with session_factory() as s:
        rahul = (await s.execute(
            select(Candidate).where(Candidate.name == "Rahul Verma", Candidate.organization_id == (
                await s.get(TwinConversation, uuid.UUID(data["conversation_id"]))).organization_id)
        )).scalar_one()
        actor = (await s.get(TwinConversation, uuid.UUID(data["conversation_id"]))).user_id
    from recruiter_ai.domain.erasure import erase_candidate

    async with session_factory() as s:
        await erase_candidate(s, organization_id=rahul.organization_id, candidate_id=rahul.id, actor_user_id=actor)
        await s.commit()
    async with session_factory() as s:
        report = (await s.execute(
            select(PilotFeedback).where(PilotFeedback.twin_message_id == uuid.UUID(msg_id))
        )).scalar_one()
    assert "Rahul" not in report.message and "Verma" not in report.message
