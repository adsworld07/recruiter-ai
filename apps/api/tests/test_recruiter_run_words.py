"""Recruiter run (23 Dec 2026): words a candidate or a recruiter tripped over."""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy import select

from tests.test_candidate_journey import reject, seed
from recruiter_ai.communication.email import screening_email_text
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.twin_run import TimelineEvent

WHO = dict(candidate_name="Asha Rao", role_title="Backend Engineer", organization="Northline", sender="Rohan")


# ------------------------------------------------------- "at our client" (36)


@pytest.mark.parametrize("make", [
    lambda **kw: cm.rejection_draft(**kw, applied=False), lambda **kw: cm.rejection_draft(**kw, applied=True),
    lambda **kw: cm.role_closed_draft(**kw, filled=True), lambda **kw: cm.general_draft(**kw, applied=False),
    lambda **kw: cm.cancellation_draft(**kw, when=None, standing="advance"),
])
def test_a_subject_never_says_our_client_because_only_the_agency_knows_who_that_is(make) -> None:
    subject, _ = make(**WHO, company="our client")
    assert "our client" not in subject and "Backend Engineer" in subject
    assert "at PayNest" in make(**WHO, company="PayNest")[0]
    assert "at Northline" in make(**WHO)[0]


# ------------------------------------------ the same person, the same note (33)


async def test_the_note_offered_on_their_page_is_the_one_drafted_in_bulk(client, session_factory) -> None:
    s = await seed(client, session_factory, "wd1")
    await reject(client, s["app_id"])
    shown = (await client.get(f"/v1/applications/{s['app_id']}/messages/preview?kind=rejection")).json()
    drafted = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert (shown["subject"], shown["body"]) == (drafted["subject"], drafted["body"])
    assert "We have been considering you" in shown["body"] and "your application" not in shown["body"]


def test_the_closing_email_thanks_for_interest_only_when_they_applied() -> None:
    for filled in (True, False):
        added = cm.role_closed_draft(**WHO, filled=filled, applied=False)[1]
        assert "your interest" not in added and "We have been considering you for the Backend Engineer role" in added
        assert "Thank you for your interest" in cm.role_closed_draft(**WHO, filled=filled, applied=True)[1]


async def test_the_closing_email_knows_who_the_recruiter_added(client, session_factory) -> None:
    s = await seed(client, session_factory, "wd4")
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json={"outcome": "stopped", "reason": "Budget", "acknowledge_loose_ends": True, "draft_role_closed_emails": True})
    assert res.status_code == 200, res.text
    [m] = [m for m in (await client.get(f"/v1/applications/{s['app_id']}/messages")).json() if m["kind"] == "role_closed"]
    assert "We have been considering you" in m["body"] and "your interest" not in m["body"]


async def test_someone_already_told_is_not_offered_the_same_email_again(client, session_factory) -> None:
    from tests.test_candidate_journey import approve, run_send

    s = await seed(client, session_factory, "wd3")
    preview = f"/v1/applications/{s['app_id']}/messages/preview?kind=rejection"
    await reject(client, s["app_id"])
    drafted = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert (await client.get(preview)).json()["already_told_at"] is None  # a draft tells nobody
    await approve(client, drafted)
    await run_send(session_factory, drafted["id"])
    decision = (await client.get(f"/v1/applications/{s['app_id']}/decisions")).json()[0]
    assert (await client.post(f"/v1/applications/{s['app_id']}/decisions/{decision['id']}/undo")).status_code in (200, 201)
    await reject(client, s["app_id"])
    assert (await client.get(preview)).json()["already_told_at"]


async def test_someone_who_applied_is_thanked_for_applying(client, session_factory) -> None:
    s = await seed(client, session_factory, "wd2")
    async with session_factory() as ss:
        (await ss.get(CandidateApplication, UUID(s["app_id"]))).source = "public_application"
        await ss.commit()
    shown = (await client.get(f"/v1/applications/{s['app_id']}/messages/preview?kind=rejection")).json()
    assert "the time you put into your application" in shown["body"]


# -------------------------------------------- one question is one question (48)


def test_the_screening_email_says_one_question_and_why_they_hear_from_us() -> None:
    subject, body = screening_email_text("Asha Rao", "Backend Engineer", "Northline", link="L", company="our client", applied=False)
    assert subject == "A question about the Backend Engineer role"
    assert "We have your details and are considering you for the Backend Engineer role at our client." in body
    assert "one question" in body and "A few questions" not in subject + body
    _, applied = screening_email_text("Asha Rao", "Backend Engineer", "Northline", link="L", applied=True)
    assert "Thank you for applying for the Backend Engineer role." in applied


# ------------------------------------------------------- "edited the general" (46)


async def test_activity_names_an_email_in_plain_words(client, session_factory) -> None:
    s = await seed(client, session_factory, "wd3")
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages", json={})).json()
    res = await client.patch(f"/v1/messages/{draft['id']}", json={"subject": "Hello", "body": "Hi Asha"})
    assert res.status_code == 200, res.text
    async with session_factory() as ss:
        [e] = (await ss.execute(select(TimelineEvent).where(TimelineEvent.title == "Message Edited"))).scalars().all()
    assert e.why == "Rina Recruiter edited the email."
