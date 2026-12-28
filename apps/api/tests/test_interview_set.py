"""B-06: one approval covers the invitation, the confirmation and one reminder,
each shown in full. The only thing filled in later is which of the approved
times the candidate chose. B-07: the role's interview plan. B-17: panels."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import select, update

from tests.test_candidate_journey import INTERVIEW, approve, fake_provider, future_slots, run_send, seed
from tests.test_next_steps_api import decide
from recruiter_ai.communication import message_tasks
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.candidate_messages import invitation_draft
from recruiter_ai.domain.interview_plan import suggest
from recruiter_ai.domain.interviews import spoken
from recruiter_ai.domain.models.journey import CandidateMessage, Interview

SET = ("interview_invitation", "interview_confirmation", "interview_reminder")


async def book(client, s, **over) -> dict:
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(2, 5), **over})
    assert res.status_code == 201, res.text
    return res.json()


async def approve_set(client, created, kinds=SET):
    items = [created["invitation"], *created["followups"]]
    return await client.post("/v1/messages/approve", json={"items": [
        {"message_id": m["id"], "recipient_email": m["recipient_email"], "content_hash": m["content_hash"]}
        for m in items if m["kind"] in kinds]})


async def message(session_factory, kind) -> CandidateMessage:
    async with session_factory() as ss:
        return (await ss.execute(select(CandidateMessage).where(CandidateMessage.kind == kind)
                                 .order_by(CandidateMessage.created_at.desc()))).scalars().first()


async def choose(client, created, index=0):
    token = cm.derive_interview_token(UUID(created["invitation"]["id"]))
    res = await client.post(f"/v1/i/{token}", json={"slot_start": created["interview"]["slots"][index]["start"]})
    assert res.status_code == 200, res.text
    return token


async def test_the_three_texts_are_shown_and_one_approval_covers_exactly_them(client, session_factory, app) -> None:
    s = await seed(client, session_factory, "set1")
    created = await book(client, s)
    assert [m["kind"] for m in created["followups"]] == list(SET[1:])
    for m in created["followups"]:
        assert "[the time they choose]" in m["fixed_block"] and "https://meet.example.com/abc" in m["fixed_block"]
    res = await approve_set(client, created)
    assert res.status_code == 200 and res.json()["approved"] == 3
    # Only the invitation goes now. The others wait for a time to be chosen.
    assert res.json()["queued"] == 1
    states = {m["kind"]: m["delivery_state"] for m in res.json()["messages"]}
    assert states == {"interview_invitation": "queued", "interview_confirmation": "scheduled", "interview_reminder": "scheduled"}
    later = (await message(session_factory, "interview_confirmation")).id
    assert (await client.post(f"/v1/messages/{later}/send")).status_code == 409  # not before they choose


async def test_choosing_a_time_confirms_it_and_the_reminder_goes_a_day_before(client, session_factory, app, settings) -> None:
    s = await seed(client, session_factory, "set2")
    created = await book(client, s)
    await approve_set(client, created)
    await run_send(session_factory, created["invitation"]["id"])
    app.state.arq_pool.enqueue_job.reset_mock()
    token = await choose(client, created, 1)
    confirmation = await message(session_factory, "interview_confirmation")
    queued = [c.args for c in app.state.arq_pool.enqueue_job.await_args_list if c.args[0] == "send_candidate_message"]
    assert queued == [("send_candidate_message", confirmation.id)]
    sent = (await run_send(session_factory, str(confirmation.id))).send_email.await_args.kwargs
    when = created["interview"]["slots"][1]["label"]
    assert when in sent["text"] and "[the time" not in sent["text"] and f"/i/{token}" in sent["text"]
    assert sent["to_email"] == "asha@example.com"

    reminder = await message(session_factory, "interview_reminder")
    start = datetime.fromisoformat(created["interview"]["slots"][1]["start"])
    assert reminder.send_at == start - timedelta(hours=24)
    provider = fake_provider()
    ctx = {"session_factory": session_factory, "email_provider": provider}
    await message_tasks.send_due_reminders(ctx, now=start - timedelta(hours=25))
    assert provider.send_email.await_count == 0
    for _ in range(2):  # running the sweep twice sends once
        await message_tasks.send_due_reminders(ctx, now=start - timedelta(hours=24))
    assert provider.send_email.await_count == 1 and when in provider.send_email.await_args.kwargs["text"]


async def test_what_was_not_approved_is_never_sent(client, session_factory, app, settings) -> None:
    s = await seed(client, session_factory, "set3")
    created = await book(client, s)
    await approve_set(client, created, kinds=("interview_invitation",))
    await run_send(session_factory, created["invitation"]["id"])
    app.state.arq_pool.enqueue_job.reset_mock()
    await choose(client, created)
    assert not [c for c in app.state.arq_pool.enqueue_job.await_args_list if c.args[0] == "send_candidate_message"]
    confirmation = await message(session_factory, "interview_confirmation")
    assert confirmation.status == "draft"
    # An unapproved extra isn't a task for the recruiter either.
    step = (await client.get(f"/v1/applications/{s['app_id']}")).json()["next_step"]
    assert step["kind"] == "interview_booked"
    # Approved later, the confirmation goes at once and the reminder waits its turn.
    res = await approve_set(client, created, kinds=SET[1:])
    assert res.status_code == 200, res.text
    assert {m["kind"]: m["delivery_state"] for m in res.json()["messages"]} == {
        "interview_confirmation": "queued", "interview_reminder": "scheduled"}


@pytest.mark.parametrize("how", ["cancel", "reschedule", "withdrew"])
async def test_a_change_of_plan_stops_what_has_not_been_sent(client, session_factory, settings, how) -> None:
    s = await seed(client, session_factory, f"set4{how}")
    created = await book(client, s)
    await approve_set(client, created)
    await run_send(session_factory, created["invitation"]["id"])
    await choose(client, created)
    iid = created["interview"]["id"]
    reminder = await message(session_factory, "interview_reminder")
    if how == "cancel":
        assert (await client.post(f"/v1/interviews/{iid}/cancel", json={})).status_code == 200
    elif how == "reschedule":
        res = await client.post(f"/v1/interviews/{iid}/reschedule", json={**INTERVIEW, "slots": future_slots(1, 8)})
        assert res.status_code == 201, res.text
        await approve(client, res.json()["invitation"])
        await run_send(session_factory, res.json()["invitation"]["id"])
    else:
        await decide(client, s["app_id"], "withdrew", "Took another job")
    provider = fake_provider()
    await message_tasks.send_due_reminders({"session_factory": session_factory, "email_provider": provider}, now=reminder.send_at)
    assert provider.send_email.await_count == 0
    async with session_factory() as ss:
        assert (await ss.get(CandidateMessage, reminder.id)).status == "cancelled"


async def test_no_reminder_when_the_interview_is_tomorrow(client, session_factory) -> None:
    s = await seed(client, session_factory, "set5")
    soon = (datetime.now(UTC) + timedelta(hours=20)).isoformat()
    created = await book(client, s, slots=[soon])
    await approve_set(client, created)
    await run_send(session_factory, created["invitation"]["id"])
    await choose(client, created)
    assert (await message(session_factory, "interview_reminder")).status == "cancelled"


# ---------------------------------------------------------------- plan


async def test_a_plan_is_proposed_from_the_criteria_and_saved(client, session_factory) -> None:
    s = await seed(client, session_factory, "plan1")
    url = f"/v1/hiring-goals/{s['goal_id']}/interview-plan"
    start = (await client.get(url)).json()
    assert start["steps"] == []
    covered = {n for step in start["suggested"] for n in step["covers_names"]}
    assert "Python" in covered and 1 <= len(start["suggested"]) <= 4
    step = {"name": "Skills interview", "duration_minutes": 60, "interviewer_name": "Dev", "interviewer_email": "dev@example.com",
            "covers": start["suggested"][-1]["covers"]}
    saved = await client.put(url, json={"steps": [{"name": "Intro call", "duration_minutes": 20, "covers": []}, step]})
    assert saved.status_code == 200, saved.text
    steps = (await client.get(url)).json()["steps"]
    assert [x["name"] for x in steps] == ["Intro call", "Skills interview"] and all(x["id"] for x in steps)
    assert (await client.put(url, json={"steps": [step] * 5})).status_code == 422
    assert (await client.put(url, json={"steps": [{**step, "covers": [s["app_id"]]}]})).status_code == 422


async def test_an_interview_remembers_its_round(client, session_factory) -> None:
    s = await seed(client, session_factory, "plan2")
    url = f"/v1/hiring-goals/{s['goal_id']}/interview-plan"
    steps = (await client.put(url, json={"steps": [{"name": "Skills interview", "duration_minutes": 60, "covers": []}]})).json()["steps"]
    created = await book(client, s, plan_step=steps[0]["id"])
    assert created["interview"]["plan_step"] == steps[0]["id"]
    bad = await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(), "plan_step": "nope"})
    assert bad.status_code == 422


# ---------------------------------------------------------------- panel

PANEL = [{"name": "Mina Panel", "email": "mina@example.com"}]


async def held(session_factory, iid, ended: datetime) -> None:
    async with session_factory() as ss:
        await ss.execute(update(Interview).where(Interview.id == UUID(iid)).values(
            status="confirmed", confirmed_start=ended - timedelta(minutes=45), confirmed_via="recruiter"))
        await ss.commit()


async def test_everyone_on_a_panel_is_waited_for(client, session_factory) -> None:
    s = await seed(client, session_factory, "panel1")
    created = await book(client, s, panel=PANEL)
    iid = created["interview"]["id"]
    assert [p["name"] for p in created["interview"]["panel"]] == ["Mina Panel"]
    assert "Dev Interviewer and Mina Panel" in created["invitation"]["fixed_block"]
    await held(session_factory, iid, datetime.now(UTC) - timedelta(minutes=5))

    async def give(name):
        res = await client.post(f"/v1/applications/{s['app_id']}/feedback", json={
            "interview_id": iid, "interviewer_name": name, "interview_type": "Technical", "recommendation": "recommend",
            "strengths": "Clear.", "submit": True})
        assert res.status_code == 201, res.text
        return (await client.get(f"/v1/applications/{s['app_id']}")).json()["next_step"]

    before = (await client.get(f"/v1/applications/{s['app_id']}")).json()["next_step"]
    assert "Dev Interviewer and Mina Panel" in before["label"]
    step = await give("Dev Interviewer")
    assert step["phase"] == "interviewing" and "Mina Panel" in step["label"] and "Dev" not in step["label"]
    assert (await give("Mina Panel"))["phase"] == "deciding"


async def test_a_panelist_cannot_be_double_booked(client, session_factory) -> None:
    s = await seed(client, session_factory, "panel2")
    first = await book(client, s, panel=PANEL)
    slot = first["interview"]["slots"][0]["start"]
    assert (await client.post(f"/v1/interviews/{first['interview']['id']}/confirm", json={"slot_start": slot})).status_code == 200
    ben = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Ben", "email": "ben@example.com"})).json()["application_id"]
    res = await client.post(f"/v1/applications/{ben}/interviews", json={
        **INTERVIEW, "slots": [slot], "interviewer_name": "Mina Panel", "interviewer_email": "mina@example.com"})
    assert "Mina Panel" in " ".join(res.json()["warnings"])
    clash = await client.post(f"/v1/interviews/{res.json()['interview']['id']}/confirm", json={"slot_start": slot})
    assert clash.status_code == 409


async def test_the_same_person_is_not_listed_twice(client, session_factory) -> None:
    s = await seed(client, session_factory, "panel3")
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews", json={
        **INTERVIEW, "slots": future_slots(), "panel": [{"name": "Dev", "email": "DEV@example.com"}]})
    assert res.status_code == 422


def test_a_round_is_named_the_way_a_person_would() -> None:
    """Seen live: "invite you to a introduction call interview"."""
    assert spoken("Introduction call") == "introduction call"
    assert spoken("Team Interview") == "team interview"
    assert spoken("Technical") == "technical interview"
    assert spoken("HR", lower=False) == "HR interview"
    body = invitation_draft(candidate_name="Asha", role_title="Engineer", organization="Walk", sender="Robin",
                            interview_type="Introduction call", rescheduled=False)[1]
    assert "invite you to an introduction call." in body
    assert "invite you to a technical interview." in invitation_draft(
        candidate_name="Asha", role_title="Engineer", organization="Walk", sender="Robin", interview_type="Technical", rescheduled=False)[1]


def test_an_approved_profile_still_gets_a_skills_round() -> None:
    """Requirements saved from the profile carry no kind ("other"); they are
    things to find out, so they belong in the skills round."""
    reqs = [SimpleNamespace(stable_id=n, importance="must_have", type=t) for n, t in (("python", "other"), ("ownership", "quality"))]
    assert [(s["name"], s["covers"]) for s in suggest(reqs)] == [
        ("Introduction call", []), ("Skills interview", ["python"]), ("Team interview", ["ownership"])]
