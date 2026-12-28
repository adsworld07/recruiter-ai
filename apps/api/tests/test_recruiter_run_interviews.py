"""Recruiter run (23 Dec 2026): what scheduling two real interviews turned up.

The free times were the first three half hours of a morning, and for a London
role they were 03:30 in London; the calendar entry read in the wrong zone and
linked a client to a page they can't open; an interviewer whose interview had
moved was told there was "nothing to do here".
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from tests.test_calendar_sync import (  # noqa: F401
    confirmed_interview,
    connect,
    fake_calendar,
    me,
    next_weekday_local,
)
from tests.test_candidate_journey import INTERVIEW, approve, future_slots, run_send, seed
from tests.test_interviewer_link import confirm, token_of
from tests.test_next_step import NOW, ago, facts, interview
from tests.test_sim_p12_interviewer_told import DEV, mails
from recruiter_ai.calendar import availability
from recruiter_ai.calendar import sync as calendar_sync
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.next_step import Attention, next_step

INDIA, LONDON = ZoneInfo("Asia/Kolkata"), ZoneInfo("Europe/London")
WEEKDAYS = {"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"}


def slots_for(zone: ZoneInfo, *, minutes: int = 45, busy=(), days: int = 5) -> list[datetime]:
    start = datetime(2027, 1, 4, 0, 0, tzinfo=INDIA)  # a Monday
    found = availability.free_slots(
        [availability.Participant("Rohan", "Asia/Kolkata", WEEKDAYS, list(busy))], display_timezone=zone.key,
        duration_minutes=minutes, range_start=start, range_end=start + timedelta(days=days), now=start)
    return [s.astimezone(zone) for s in found]


# ------------------------------------------------------------- free times (55, 129)


def test_an_empty_day_is_offered_from_morning_to_late_afternoon() -> None:
    monday = [s.strftime("%H:%M") for s in slots_for(INDIA) if s.day == 4]
    assert monday == ["09:00", "13:00", "17:00"]


def test_a_day_with_one_gap_offers_only_what_fits_without_running_into_itself() -> None:
    day = datetime(2027, 1, 4, tzinfo=INDIA)
    busy = [availability.Busy(day.replace(hour=9), day.replace(hour=14)), availability.Busy(day.replace(hour=16), day.replace(hour=18))]
    monday = [s for s in slots_for(INDIA, busy=busy) if s.day == 4]
    assert monday and all(b - a >= timedelta(hours=1) for a, b in zip(monday, monday[1:], strict=False))
    assert all(14 <= s.hour < 16 for s in monday)


def test_nobody_is_offered_an_interview_in_the_middle_of_their_night() -> None:
    found = slots_for(LONDON)
    assert found
    assert all(8 <= s.hour and (s + timedelta(minutes=45)).hour < 20 for s in found)
    assert all(s.astimezone(INDIA).hour >= 9 and (s.astimezone(INDIA) + timedelta(minutes=45)).time().hour < 18 for s in found)


async def test_it_says_so_when_no_time_suits_both_places(client, session_factory, fake_calendar) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rri1")
    await connect(client)
    body = (await client.post(f"/v1/applications/{s['app_id']}/interviews/free-times", json={
        "interviewer_user_ids": [await me(client)], "timezone": "America/Los_Angeles"})).json()
    assert body["slots"] == []
    assert "daytime" in body["message"] and "Los Angeles" in body["message"] and "type" in body["message"].lower()


# ------------------------------------------------------------- the calendar entry (130, 131)


async def test_the_calendar_entry_is_in_the_interviews_time_zone(client, session_factory, fake_calendar) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rri2")
    await connect(client)
    start = next_weekday_local(16).astimezone(LONDON).replace(hour=11, minute=0)
    body = {**INTERVIEW, "timezone": "Europe/London", "interviewer_user_id": await me(client), "interviewer_name": None,
            "interviewer_email": None, "slots": [start.strftime("%Y-%m-%dT%H:%M")]}
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json=body)).json()["interview"]
    await client.post(f"/v1/interviews/{made['id']}/confirm", json={"slot_start": made["slots"][0]["start"]})
    await calendar_sync.reconcile_interview(session_factory, UUID(made["id"]))
    spec = next(iter(fake_calendar.events.values()))["spec"]
    assert spec.timezone == "Europe/London"
    assert f"When: {made['slots'][0]['label']}" in spec.description
    assert "/applications/" in spec.description  # everyone on it has a Recruiter AI account


async def test_google_and_outlook_are_given_that_time_zone(monkeypatch) -> None:
    import httpx

    from tests.conftest import get_settings
    from recruiter_ai.calendar import providers

    sent: list[dict] = []

    async def fake(method, url, **kw):
        sent.append(kw["json"])
        return httpx.Response(200, json={"id": "e1"}, request=httpx.Request(method, url))

    monkeypatch.setattr(providers, "_request", fake)
    at = datetime(2027, 7, 6, 9, 0, tzinfo=UTC)  # 10:00 in London, in summer
    spec = providers.EventSpec("k", "s", "d", at, at + timedelta(minutes=45), timezone="Europe/London")
    await providers.GoogleCalendarProvider(get_settings()).create_event("t", spec)
    await providers.MicrosoftCalendarProvider(get_settings()).create_event("t", spec)
    google, outlook = sent
    assert google["start"]["timeZone"] == "Europe/London"
    assert datetime.fromisoformat(google["start"]["dateTime"].replace("Z", "+00:00")) == at
    assert outlook["start"] == {"dateTime": "2027-07-06T10:00:00", "timeZone": "Europe/London"}
    assert outlook["end"] == {"dateTime": "2027-07-06T10:45:00", "timeZone": "Europe/London"}


async def test_someone_outside_the_workspace_is_not_sent_a_link_they_cannot_open(client, session_factory, fake_calendar) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rri3")
    await connect(client)
    body = {**INTERVIEW, "interviewer_user_id": await me(client), "interviewer_name": None, "interviewer_email": None,
            "panel": [{"name": "Vivek Client", "email": "vivek@client.example.com"}],
            "slots": [next_weekday_local(14).strftime("%Y-%m-%dT%H:%M")]}
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json=body)).json()["interview"]
    await client.post(f"/v1/interviews/{made['id']}/confirm", json={"slot_start": made["slots"][0]["start"]})
    await calendar_sync.reconcile_interview(session_factory, UUID(made["id"]))
    spec = next(iter(fake_calendar.events.values()))["spec"]
    assert "vivek@client.example.com" in spec.attendees
    assert "/applications/" not in spec.description


# ------------------------------------------------------------- the interviewer (64, 65)


async def test_a_moved_interview_is_told_in_the_agencys_name(client, session_factory) -> None:
    s = await seed(client, session_factory, "rri4")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    first = await confirm(client, session_factory, made)
    assert first[DEV]["from_name"] == "rri4"
    await client.post(f"/v1/interviews/{made['interview']['id']}/cancel", json={"reason": ""})
    ended = (await mails(session_factory, made["interview"]["id"]))[DEV]
    assert ended["from_name"] == "rri4" and ended["reply_to"]


async def test_the_old_link_says_where_the_interview_went(client, session_factory) -> None:
    s = await seed(client, session_factory, "rri5")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    token = token_of((await confirm(client, session_factory, made))[DEV])
    new = (await client.post(f"/v1/interviews/{made['interview']['id']}/reschedule",
                             json={**INTERVIEW, "slots": future_slots(1, 6)})).json()
    await approve(client, new["invitation"])
    await run_send(session_factory, new["invitation"]["id"])
    moving = (await client.get(f"/v1/public/feedback/{token}")).json()
    assert moving["heading"] == "This interview is moving"
    assert "email you" in moving["message"]

    slot = new["interview"]["slots"][0]
    assert (await client.post(f"/v1/interviews/{new['interview']['id']}/confirm", json={"slot_start": slot["start"]})).status_code == 200
    moved = (await client.get(f"/v1/public/feedback/{token}")).json()
    assert moved["heading"] == "This interview has moved" and slot["label"] in moved["message"]
    assert "Asha" not in str(moved)  # an old link still names nobody

    await client.post(f"/v1/interviews/{new['interview']['id']}/cancel", json={"reason": "Budget gone"})
    off = (await client.get(f"/v1/public/feedback/{token}")).json()
    assert off["heading"] == "This interview was cancelled" and "Budget" not in str(off)


async def test_someone_taken_off_the_interview_is_not_told_its_new_time(client, session_factory) -> None:
    s = await seed(client, session_factory, "rri6")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    token = token_of((await confirm(client, session_factory, made))[DEV])
    new = (await client.post(f"/v1/interviews/{made['interview']['id']}/reschedule", json={
        **INTERVIEW, "interviewer_name": "Ravi", "interviewer_email": "ravi@example.com", "slots": future_slots(1, 6)})).json()
    slot = new["interview"]["slots"][0]
    await client.post(f"/v1/interviews/{new['interview']['id']}/confirm", json={"slot_start": slot["start"]})
    page = (await client.get(f"/v1/public/feedback/{token}")).json()
    assert slot["label"] not in str(page) and "don't need to attend" in page["message"]


# ------------------------------------------------------------- what the candidate reads (70)


async def test_times_they_asked_for_are_not_an_apology_for_moving_them(client, session_factory) -> None:
    from sqlalchemy import update

    from recruiter_ai.domain.models.journey import Interview

    s = await seed(client, session_factory, "rri7")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    await approve(client, made["invitation"])
    await run_send(session_factory, made["invitation"]["id"])
    async with session_factory() as ss:
        await ss.execute(update(Interview).where(Interview.id == UUID(made["interview"]["id"])).values(candidate_note="Mornings only"))
        await ss.commit()
    new = (await client.post(f"/v1/interviews/{made['interview']['id']}/reschedule",
                             json={**INTERVIEW, "slots": future_slots(1, 6)})).json()
    body = new["invitation"]["body"]
    assert "sorry" not in body and "We need to change" not in body
    assert "Thank you for letting us know" in body


# ------------------------------------------------------------- where they stand (62)


def test_an_invitation_nobody_was_sent_is_not_interviewing() -> None:
    drafted = facts(action="advance", interviews=[interview(status="draft", start=None, end=None, when=None, invitation="draft")])
    step = next_step(drafted)
    assert step.phase == "shortlisted" and step.kind == "send_invitation"
    sent = facts(action="advance", interviews=[interview(status="proposed", start=None, end=None, when=None, invitation="sent")])
    assert next_step(sent).phase == "interviewing"


# ------------------------------------------- the local rerun (162, 163, 164)


def test_new_times_already_drafted_are_the_next_step_not_the_request_for_them() -> None:
    old = interview(id="old", status="proposed", start=None, end=None, when=None, last_slot=NOW + timedelta(days=2),
                    candidate_note="Evenings only", replied_at=ago(hours=2))
    new = interview(id="new", status="draft", start=None, end=None, when=None, invitation="draft", replaces="old", created_at=ago(hours=1))
    asked = Attention("interview_times", None, ago(hours=2))
    before = next_step(facts(action="advance", interviews=[old], attention=asked))
    assert (before.kind, before.action) == ("interview_times", "Offer times")
    step = next_step(facts(action="advance", interviews=[old, new], attention=asked))
    assert (step.kind, step.action) == ("send_invitation", "Send new times")
    assert step.label == "New times for the technical interview haven't been sent. They can't make the earlier ones."
    assert step.client_replied  # they answered, and are still waiting for us


async def test_the_page_stops_asking_them_to_choose_once_they_say_none_work(client, session_factory) -> None:
    s = await seed(client, session_factory, "rri8")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, made["invitation"])
    await run_send(session_factory, made["invitation"]["id"])
    token = cm.derive_interview_token(UUID(made["invitation"]["id"]))
    assert "Choose a time" in (await client.get(f"/v1/i/{token}")).json()["status_text"]
    after = (await client.post(f"/v1/i/{token}", json={"none_work": True, "note": "Evenings"})).json()
    assert after["said_none_work"] and "Choose" not in after["status_text"]
    assert after["status_text"] == "Waiting for new times."


async def test_every_email_to_an_interviewer_greets_them_by_first_name(client, session_factory, settings) -> None:
    from sqlalchemy import update

    from tests.test_candidate_journey import fake_provider
    from recruiter_ai.communication import emails, feedback_tasks
    from recruiter_ai.domain.models.journey import Interview

    s = await seed(client, session_factory, "rri9")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews",
                              json={**INTERVIEW, "interviewer_name": "Karan Shah", "slots": future_slots()})).json()
    sent = [(await confirm(client, session_factory, made))[DEV]]
    async with session_factory() as ss:
        await ss.execute(update(Interview).values(confirmed_start=datetime.now(UTC) - timedelta(minutes=46)))
        await ss.commit()
    provider = fake_provider()
    await feedback_tasks.run(session_factory, settings, provider=provider)
    sent += [c.kwargs for c in provider.send_email.await_args_list]
    assert len(sent) == 2
    sent.append(emails.feedback_request(app_url="https://x", link="https://x/f/t", interviewer="Karan Shah", candidate="Asha", role="Engineer",
                                        company="Northline", asker="Rohan")._asdict())
    for mail in sent:
        # The company's name and the heading come first; the greeting opens the message itself.
        assert "\n\nHi Karan,\n\n" in mail["text"] and ">Hi Karan,</p>" in mail["html"] and "Karan Shah," not in mail["text"]


async def test_an_interviewer_is_greeted_when_a_time_is_cancelled_or_moved_too(client, session_factory) -> None:
    s = await seed(client, session_factory, "rri10")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews",
                              json={**INTERVIEW, "interviewer_name": "Leena Joseph", "slots": future_slots()})).json()
    await confirm(client, session_factory, made)
    await client.post(f"/v1/interviews/{made['interview']['id']}/cancel", json={"reason": ""})
    mail = (await mails(session_factory, made["interview"]["id"]))[DEV]
    assert "\n\nHi Leena,\n\nAsha Testcase's " in mail["text"] and "is cancelled" in mail["text"]
    assert "Hi Leena," in mail["html"]
