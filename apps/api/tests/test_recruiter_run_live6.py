"""Recruiter run, 24 Dec 2026, a whole role filmed live (findings 253 to 256)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest

from tests.test_candidate_journey import INTERVIEW, approve, fake_provider, future_slots, run_send, seed
from tests.test_next_step import NOW, facts, interview
from tests.test_role_review import advance, share
from tests.test_sim_p05_client_replies import replies, says, step
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.next_step import ClientReply, next_step
from recruiter_ai.twin.search_room.journey import _standing_line

HOUR = timedelta(hours=1)


@pytest.fixture
def mail(monkeypatch):
    provider = fake_provider()
    monkeypatch.setattr("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", lambda _s: provider)
    return provider


def booked(**over):
    meeting = interview(status="confirmed", start=NOW + timedelta(days=4), end=NOW + timedelta(days=4, hours=1),
                   when="Mon 28 Dec, 13:00", created_at=NOW - 5 * HOUR)
    base = {"action": "advance", "action_at": NOW - 6 * HOUR, "interviews": [meeting],
            "client": (ClientReply("Anita", "yes", "Please make the offer at 20.", NOW - HOUR),)}
    return facts(**{**base, **over})


def test_a_clients_yes_after_the_interview_was_booked_needs_the_recruiter() -> None:
    now = next_step(booked())
    assert (now.who, now.kind, now.action, now.client_replied) == ("you", "client_yes", "Decide", True)
    assert "Anita said yes" in now.label and "Please make the offer at 20" in now.label
    assert "Mon 28 Dec, 13:00" in now.label  # the interview is still named
    assert now.phase == "interviewing" and now.since == NOW - HOUR


def test_a_yes_the_recruiter_has_acted_on_stops_asking() -> None:
    yes = ClientReply("Anita", "yes", "", NOW - 8 * HOUR)
    assert next_step(booked(client=(yes,))).kind == "interview_booked"  # they arranged the interview after it
    kept = ClientReply("Anita", "yes", "", NOW - HOUR, settled=True)
    assert next_step(booked(client=(kept,))).kind == "interview_booked"
    assert next_step(booked(action="offer_made", action_at=NOW)).kind == "offer_answer"


def test_what_the_recruiter_must_do_for_the_interview_comes_before_a_yes() -> None:
    late = interview(status="proposed", start=None, end=None, when=None, last_slot=NOW + timedelta(days=2), candidate_note="None work", created_at=NOW - 5 * HOUR)
    assert next_step(booked(interviews=[late])).kind == "new_times"


def test_the_twin_says_a_yes_once_and_still_names_the_interview() -> None:
    f = booked()
    line = _standing_line(SimpleNamespace(facts=f, step=next_step(f)), None)
    assert line.count("Anita said yes") == 1 and "Mon 28 Dec, 13:00" in line


async def test_the_recruiter_can_keep_the_interview_after_a_yes(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "cy1")
    await advance(client, s)
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, made["invitation"])
    await run_send(session_factory, made["invitation"]["id"])
    token = cm.derive_interview_token(UUID(made["invitation"]["id"]))
    slot = (await client.get(f"/v1/i/{token}")).json()["slots"][0]
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": slot["start"]})).status_code == 200
    review, _ = await share(client, s, mail)
    await says(client, review, s["app_id"], "yes", "Please make the offer.")
    assert (await step(client, s["app_id"]))["kind"] == "client_yes"
    [r] = await replies(client, s["app_id"])
    assert (await client.post(f"/v1/role-review-responses/{r['id']}/keep")).json()["kept"] is True
    assert (await step(client, s["app_id"]))["kind"] == "interview_booked"
    # Something new from them asks again.
    await says(client, review, s["app_id"], "yes", "Any news?")
    assert (await step(client, s["app_id"]))["kind"] == "client_yes"
    # Writing back answers it too.
    [r] = await replies(client, s["app_id"])
    assert (await client.post(f"/v1/role-review-responses/{r['id']}/reply", json={"text": "Offer goes out today."})).status_code == 200
    assert (await step(client, s["app_id"]))["kind"] == "interview_booked"


def test_cancelling_an_interview_after_an_offer_does_not_put_the_offer_in_doubt() -> None:
    _, body = cm.cancellation_draft(candidate_name="Kavya Raman", role_title="Customer Success Manager", organization="Northline",
                                    sender="Rohan", when="Mon 28 Dec, 13:00", standing="offer_made")
    assert "offer still stands" in body and "Mon 28 Dec, 13:00" in body
    assert "next steps" not in body and "inconvenience" not in body


async def test_a_second_shortlist_the_same_day_has_a_subject_of_its_own(client, session_factory, mail) -> None:
    """Gmail stacks an email with a repeated subject and folds its link away, so the second looked empty."""
    s = await seed(client, session_factory, "sd1")
    await advance(client, s)
    ask = {"name": "Priya", "email": "priya@client.example.com"}
    subjects = []
    for _ in range(3):
        shown = await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews/preview", json=ask)
        assert (await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews", json=ask)).status_code == 201
        subjects.append(mail.send_email.await_args.kwargs["subject"])
        assert shown.json()["email"]["subject"] == subjects[-1]  # what was previewed is what went
    assert len(set(subjects)) == 3 and subjects[1] == f"{subjects[0]} (2)" and subjects[2] == f"{subjects[0]} (3)"
    other = {"name": "Dev", "email": "dev@client.example.com"}
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews", json=other)
    assert mail.send_email.await_args.kwargs["subject"] == subjects[0]


async def test_a_second_invitation_after_a_cancelled_one_has_a_subject_of_its_own(client, session_factory) -> None:
    s = await seed(client, session_factory, "sd2")
    url = f"/v1/applications/{s['app_id']}/interviews"
    first = (await client.post(url, json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, first["invitation"])
    await run_send(session_factory, first["invitation"]["id"])
    await client.post(f"/v1/interviews/{first['interview']['id']}/cancel", json={})
    second = (await client.post(url, json={**INTERVIEW, "slots": future_slots(1, days=6)})).json()
    assert second["invitation"]["subject"] == first["invitation"]["subject"].replace("Interview invitation", "New interview invitation")


async def test_the_recruiters_reason_is_never_shown_as_the_twins_read(client, session_factory) -> None:
    s = await seed(client, session_factory, "tr1")
    await advance(client, s)
    said = (await client.get(f"/v1/applications/{s['app_id']}/judgment")).json()
    assert said["summary"] == {"text": None, "at": None}
    assert said["recruiter_decision"]["action"] == "advance"
