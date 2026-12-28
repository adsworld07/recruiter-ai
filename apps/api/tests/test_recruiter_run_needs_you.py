"""Recruiter run (23 Dec 2026): what needs the recruiter, in the app and by email.

A candidate who couldn't make any of the offered times sat below a file that
couldn't be read, under "Nothing new since you were last here". A role closed as
filled was still in the next hourly email. People put on hold kept asking for a
screening question to be approved.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import update

from tests.test_candidate_journey import INTERVIEW, approve, future_slots, run_send, seed
from tests.test_next_step import PROPOSED, ago, facts, interview
from tests.test_next_steps_api import twin_says
from tests.test_notifications import Outbox, _workspace
from tests.test_role_review import advance
from tests.test_twin_since import since
from recruiter_ai.communication import notifications
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.next_step import Attention, loose_ends, next_step


async def cannot_make_any(client, session_factory, s, *, invited: timedelta) -> None:
    """Asha was invited `invited` ago and has just said none of the times work."""
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, made["invitation"])
    await run_send(session_factory, made["invitation"]["id"])
    async with session_factory() as ss:
        await ss.execute(update(CandidateMessage).where(CandidateMessage.id == UUID(made["invitation"]["id"]))
                         .values(sent_at=datetime.now(UTC) - invited, approved_at=datetime.now(UTC) - invited))
        await ss.commit()
    token = cm.derive_interview_token(UUID(made["invitation"]["id"]))
    res = await client.post(f"/v1/i/{token}", json={"none_work": True, "note": "Evenings only"})
    assert res.status_code == 200, res.text


# ------------------------------------------------- none of the times work (67, 136)


def test_the_wait_starts_when_they_answer_not_when_they_were_invited() -> None:
    answered = ago(minutes=20)
    s = next_step(facts(action="advance", interviews=[
        interview(**PROPOSED, invitation_at=ago(days=2), candidate_note="Evenings only", replied_at=answered)]))
    assert (s.kind, s.since, s.client_replied) == ("new_times", answered, True)


async def test_someone_who_cannot_make_any_time_comes_before_older_work(client, session_factory) -> None:
    s = await seed(client, session_factory, "ny1")
    old = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Old", "email": "old@example.com"})).json()["application_id"]
    await twin_says(session_factory, s, old, "1")
    async with session_factory() as ss:
        for model, col in ((Decision, Decision.application_id), (CandidateApplication, CandidateApplication.id)):
            await ss.execute(update(model).where(col == UUID(old)).values(created_at=datetime.now(UTC) - timedelta(days=9)))
        await ss.commit()
    await advance(client, s)
    await cannot_make_any(client, session_factory, s, invited=timedelta(days=1))
    people = (await client.get("/v1/next-steps")).json()["people"]
    assert [p["application_id"] for p in people][:2] == [s["app_id"], old]


async def test_the_next_hourly_email_says_they_need_other_times(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "ny2")
    await advance(client, s)
    await cannot_make_any(client, session_factory, s, invited=timedelta(days=1))
    outbox = Outbox()
    await notifications.run(session_factory, settings, provider=outbox)
    assert "1 person who needs other interview times" in outbox.sent[0]["text"]


async def test_home_does_not_say_nothing_new_after_an_interview_reply(client, session_factory) -> None:
    s = await seed(client, session_factory, "ny3")
    visit = datetime.now(UTC) - timedelta(minutes=5)
    await advance(client, s)
    await cannot_make_any(client, session_factory, s, invited=timedelta(days=1))
    body = await since(client, visit)
    assert body["counts"]["interview_replies"] == 1 and body["total"] == 1
    assert body["interview_replies"] == [
        {"answer": "other_times", "application_id": s["app_id"], "candidate_name": "Asha Testcase"}]


# --------------------------------------------------------- a closed role (135)


async def test_a_closed_role_is_not_in_the_hourly_email(client, session_factory, settings) -> None:
    ws = await _workspace(client, session_factory, "nyclosed")
    async with session_factory() as ss:
        (await ss.get(HiringGoal, ws["goal_id"])).status = "achieved"
        await ss.commit()
    outbox = Outbox()
    stats = await notifications.run(session_factory, settings, provider=outbox)
    assert outbox.sent == [] and stats["nothing_new"] == 1


# ------------------------------------------------------------------ on hold (85)


def test_someone_on_hold_does_not_ask_for_an_unsent_question_to_be_approved() -> None:
    f = facts(action="hold", action_at=ago(hours=3), twin_lane="2", attention=Attention("screening_approval", None, ago(days=1)))
    s = next_step(f)
    assert (s.phase, s.who, s.kind) == ("on_hold", "nobody", "on_hold")
    assert s.label == "On hold. My screening question for them is still unsent."
    assert "question_open" in loose_ends(f)  # closing the role still names it


def test_a_question_drafted_after_the_hold_is_news() -> None:
    f = facts(action="hold", action_at=ago(hours=3), twin_lane="2", attention=Attention("screening_approval", None, ago(hours=1)))
    assert next_step(f).kind == "screening_approval"
