"""D26: the candidate journey after shortlisting.

Rejection emails, interview scheduling, interview feedback and notes. The
invariants under test: nothing reaches a candidate without a recorded approval
of the exact recipient and content; editing clears an approval; uncertain
delivery is never retried automatically; no duplicate sends; undo never
pretends to recall an email; every row is tenant-scoped; erasure covers it all.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import select

from recruiter_ai.communication import message_tasks
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain import interviews as iv
from recruiter_ai.domain.interview_feedback import consolidate
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.journey import CandidateMessage, Interview, InterviewFeedback, InterviewNote
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.repositories import DomainError

from tests.conftest import register_user


def fake_provider(side_effect=None):
    return SimpleNamespace(send_email=AsyncMock(side_effect=side_effect))


async def run_send(session_factory, message_id, provider=None):
    provider = provider or fake_provider()
    await message_tasks.send_candidate_message({"session_factory": session_factory, "email_provider": provider}, UUID(message_id))
    return provider


async def seed(client, session_factory, org: str, *, email: str | None = "asha@example.com") -> dict:
    domain = "".join(ch for ch in org.lower() if ch.isalnum())
    user = await register_user(client, email=f"r@{domain}.example.com", organization_name=org, name="Rina Recruiter")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "R."})).json()["id"]
    async with session_factory() as s:
        (await s.get(HiringGoal, UUID(goal_id))).status = "published"
        s.add(Requirement(
            organization_id=UUID(user["organization_id"]), hiring_goal_id=UUID(goal_id), version=1, name="Python",
            description="Python services", importance="must_have", type="skill", source="recruiter",
            confirmation_state="confirmed",
        ))
        await s.commit()
    body = {"name": "Asha Testcase", **({"email": email} if email else {})}
    app_id = (await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json=body)).json()["application_id"]
    return {"org_id": user["organization_id"], "goal_id": goal_id, "app_id": app_id}


async def reject(client, app_id):
    res = await client.post(f"/v1/applications/{app_id}/decisions", json={"action": "reject", "reason": "Needs more Go."})
    assert res.status_code == 201, res.text
    return res.json()


async def approve(client, msg: dict, **override):
    item = {"message_id": msg["id"], "recipient_email": msg["recipient_email"], "content_hash": msg["content_hash"], **override}
    return await client.post("/v1/messages/approve", json={"items": [item]})


def future_slots(n=2, days=3):
    base = (datetime.now(UTC) + timedelta(days=days)).replace(hour=5, minute=0, second=0, microsecond=0)
    # Local wall times in Asia/Kolkata (UTC+5:30).
    return [(base + timedelta(hours=h)).astimezone(iv.validate_timezone("Asia/Kolkata")).strftime("%Y-%m-%dT%H:%M")
            for h in range(n)]


INTERVIEW = {"interview_type": "Technical", "interviewer_name": "Dev Interviewer",
             "interviewer_email": "dev@example.com", "duration_minutes": 45, "timezone": "Asia/Kolkata",
             "meeting_url": "https://meet.example.com/abc"}


# ------------------------------------------------------------------ rejection


async def test_rejection_needs_a_not_progressing_decision(client, session_factory) -> None:
    s = await seed(client, session_factory, "rj1")
    res = await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")
    assert res.status_code == 409 and "not progressing" in res.json()["error"]["message"]


async def test_rejection_draft_edit_approve_send(app, client, session_factory) -> None:
    s = await seed(client, session_factory, "rj2")
    await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert draft["status"] == "draft" and draft["recipient_email"] == "asha@example.com"
    assert "not to move forward" in draft["body"] and "Needs more Go" not in draft["body"]  # no reasons to candidates
    assert draft["reply_to"] == "r@rj2.example.com"
    # Drafting twice returns the same message (one live rejection per candidate).
    again = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert again["id"] == draft["id"]

    edited = (await client.patch(f"/v1/messages/{draft['id']}", json={"subject": draft["subject"], "body": draft["body"] + "\n\nPS."})).json()
    assert edited["content_hash"] != draft["content_hash"]
    # The hash the recruiter saw before the edit no longer approves anything.
    stale = await approve(client, edited, content_hash=draft["content_hash"])
    assert stale.status_code == 409 and "changed since you viewed" in stale.json()["error"]["message"]
    wrong_to = await approve(client, edited, recipient_email="someone@example.com")
    assert wrong_to.status_code == 409

    ok = await approve(client, edited)
    assert ok.status_code == 200 and ok.json()["approved"] == 1
    app.state.arq_pool.enqueue_job.assert_awaited_with(message_tasks.SEND_TASK, UUID(draft["id"]), _job_id=f"candidate-message:{draft['id']}")
    assert (await approve(client, edited)).status_code == 409  # not a draft any more

    provider = await run_send(session_factory, draft["id"])
    kwargs = provider.send_email.await_args.kwargs
    assert kwargs["to_email"] == "asha@example.com" and kwargs["text"].endswith("PS.\n\nPowered by Recruiter AI\n")
    assert kwargs["idempotency_key"] == f"candidate-message:{draft['id']}" and kwargs["reply_to"] == "r@rj2.example.com"
    # A duplicate job never sends twice.
    provider2 = await run_send(session_factory, draft["id"])
    provider2.send_email.assert_not_awaited()
    listed = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()
    assert listed[0]["delivery_state"] == "sent" and not listed[0]["can_cancel"] and not listed[0]["can_edit"]
    async with session_factory() as ss:
        titles = [t for (t,) in (await ss.execute(select(TimelineEvent.title).where(TimelineEvent.application_id == UUID(s["app_id"])))).all()]
    assert "Rejection Email Sent" in titles and "Message Approved" in titles


async def test_edit_after_approval_invalidates_it(client, session_factory) -> None:
    s = await seed(client, session_factory, "rj3")
    await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert (await approve(client, draft)).status_code == 200
    edited = (await client.patch(f"/v1/messages/{draft['id']}", json={"subject": "Changed", "body": draft["body"]})).json()
    assert edited["status"] == "draft" and edited["approved_at"] is None
    provider = await run_send(session_factory, draft["id"])  # the job queued at approval time
    provider.send_email.assert_not_awaited()


async def test_send_refused_if_decision_changed_or_content_tampered(client, session_factory) -> None:
    s = await seed(client, session_factory, "rj4")
    await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    await approve(client, draft)
    async with session_factory() as ss:
        msg = await ss.get(CandidateMessage, UUID(draft["id"]))
        msg.body = "tampered"  # bypassing the API: the hash no longer matches
        await ss.commit()
    provider = await run_send(session_factory, draft["id"])
    provider.send_email.assert_not_awaited()
    async with session_factory() as ss:
        msg = await ss.get(CandidateMessage, UUID(draft["id"]))
        assert msg.status == "failed" and "changed after approval" in msg.error_detail


async def test_changing_the_decision_withdraws_an_unsent_rejection(client, session_factory) -> None:
    s = await seed(client, session_factory, "rj5")
    decision = await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    await approve(client, draft)
    res = (await client.post(f"/v1/applications/{s['app_id']}/decisions/{decision['id']}/undo")).json()
    assert "withdrawn" in res["notice"]
    provider = await run_send(session_factory, draft["id"])
    provider.send_email.assert_not_awaited()
    assert (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]["status"] == "cancelled"


async def test_undo_after_send_says_the_email_cannot_be_recalled(client, session_factory) -> None:
    s = await seed(client, session_factory, "rj6")
    decision = await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    await approve(client, draft)
    await run_send(session_factory, draft["id"])
    res = (await client.post(f"/v1/applications/{s['app_id']}/decisions/{decision['id']}/undo")).json()
    assert "cannot be recalled" in res["notice"]
    assert (await client.post(f"/v1/messages/{draft['id']}/cancel")).status_code == 409


async def test_failed_send_is_retryable_uncertain_is_not(app, client, session_factory) -> None:
    s = await seed(client, session_factory, "rj7")
    await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    await approve(client, draft)
    await run_send(session_factory, draft["id"], fake_provider(EmailNotSent("HTTP 422")))
    m = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]
    assert m["delivery_state"] == "not_sent" and m["can_retry"]
    assert (await client.post(f"/v1/messages/{draft['id']}/send")).status_code == 200

    await run_send(session_factory, draft["id"], fake_provider(EmailDeliveryUncertain("timeout")))
    m = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]
    assert m["delivery_state"] == "unconfirmed" and not m["can_retry"] and m["can_confirm_delivery"]
    assert (await client.post(f"/v1/messages/{draft['id']}/send")).status_code == 409
    again = await run_send(session_factory, draft["id"])  # a stray duplicate job
    again.send_email.assert_not_awaited()
    res = await client.post(f"/v1/messages/{draft['id']}/delivery-confirmation", json={"outcome": "not_sent"})
    assert res.json()["delivery_state"] == "not_sent" and res.json()["can_retry"]


async def test_batch_approval_is_all_or_nothing(client, session_factory) -> None:
    s = await seed(client, session_factory, "rj8")
    second = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bo Second", "email": "bo@example.com"})).json()
    third = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Cy Third", "email": "cy@example.com"})).json()
    for a in (s["app_id"], second["application_id"]):
        await reject(client, a)
    res = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/rejections/drafts",
                             json={"application_ids": [s["app_id"], second["application_id"], third["application_id"]]})).json()
    assert len(res["drafts"]) == 2 and res["skipped"][0]["application_id"] == third["application_id"]
    overview = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/rejections")).json()
    assert {p["candidate_name"] for p in overview["people"]} == {"Asha Testcase", "Bo Second"}

    a, b = res["drafts"]
    items = [{"message_id": a["id"], "recipient_email": a["recipient_email"], "content_hash": a["content_hash"]},
             {"message_id": b["id"], "recipient_email": b["recipient_email"], "content_hash": "0" * 64}]
    bad = await client.post("/v1/messages/approve", json={"items": items})
    assert bad.status_code == 409 and "Nothing was approved" in bad.json()["error"]["message"]
    assert all(m["status"] == "draft" for m in [(await client.get(f"/v1/applications/{x}/messages")).json()[0]
                                                 for x in (s["app_id"], second["application_id"])])
    items[1]["content_hash"] = b["content_hash"]
    good = (await client.post("/v1/messages/approve", json={"items": items})).json()
    assert good["approved"] == 2 and good["batch_id"]


async def test_no_email_address_no_draft(client, session_factory) -> None:
    s = await seed(client, session_factory, "rj9", email=None)
    await reject(client, s["app_id"])
    res = await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")
    assert res.status_code == 409 and "no email" in res.json()["error"]["message"]


# ------------------------------------------------------------------ interviews


async def test_interview_validation(client, session_factory) -> None:
    s = await seed(client, session_factory, "iv1")
    url = f"/v1/applications/{s['app_id']}/interviews"
    assert (await client.post(url, json={**INTERVIEW, "slots": future_slots(), "timezone": "Mars/Base"})).status_code == 422
    assert (await client.post(url, json={**INTERVIEW, "slots": ["2020-01-01T10:00"]})).status_code == 422
    assert (await client.post(url, json={**INTERVIEW, "slots": future_slots(), "duration_minutes": 5})).status_code == 422
    one = future_slots(1)
    assert (await client.post(url, json={**INTERVIEW, "slots": one + one})).status_code == 422


async def test_interview_invite_pick_confirm_and_link_rules(app, client, session_factory) -> None:
    s = await seed(client, session_factory, "iv2")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(2)})).json()
    interview, invite = created["interview"], created["invitation"]
    assert interview["status"] == "draft" and invite["kind"] == "interview_invitation"
    assert "Asia/Kolkata" in invite["fixed_block"] and "Dev Interviewer" in invite["fixed_block"]

    assert (await approve(client, invite)).status_code == 200
    listed = (await client.get(f"/v1/applications/{s['app_id']}/interviews")).json()[0]
    assert listed["status"] == "proposed"
    provider = await run_send(session_factory, invite["id"])
    text = provider.send_email.await_args.kwargs["text"]
    token = text.rsplit("/i/", 1)[1].split()[0]
    assert token == cm.derive_interview_token(UUID(invite["id"]))

    view = (await client.get(f"/v1/i/{token}")).json()
    assert view["can_respond"] and len(view["slots"]) == 2 and view["meeting_url"] is None
    assert (await client.get("/v1/i/" + "0" * 32)).status_code == 404
    chosen = view["slots"][1]["start"]
    res = await client.post(f"/v1/i/{token}", json={"slot_start": chosen})
    assert res.status_code == 200 and res.json()["status"] == "confirmed" and res.json()["meeting_url"]
    app.state.arq_pool.enqueue_job.assert_awaited()
    # Same answer again: idempotent. A different slot: refused.
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": chosen})).status_code == 200
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": view["slots"][0]["start"]})).status_code == 409
    ics = await client.get(f"/v1/i/{token}/calendar.ics")
    assert ics.status_code == 200 and "BEGIN:VEVENT" in ics.text
    listed = (await client.get(f"/v1/applications/{s['app_id']}/interviews")).json()[0]
    assert listed["status"] == "confirmed" and listed["confirmed_via"] == "candidate" and not listed["can_complete"]


async def test_link_does_not_work_before_the_invitation_was_released(client, session_factory) -> None:
    s = await seed(client, session_factory, "iv3")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    token = cm.derive_interview_token(UUID(created["invitation"]["id"]))
    assert (await client.get(f"/v1/i/{token}")).status_code == 404
    await approve(client, created["invitation"])
    assert (await client.get(f"/v1/i/{token}")).status_code == 404  # approved, not yet released


async def test_cancel_after_invite_drafts_a_cancellation_and_reschedule_replaces(client, session_factory) -> None:
    s = await seed(client, session_factory, "iv4")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, created["invitation"])
    await run_send(session_factory, created["invitation"]["id"])
    token = cm.derive_interview_token(UUID(created["invitation"]["id"]))

    re = (await client.post(f"/v1/interviews/{created['interview']['id']}/reschedule",
                            json={**INTERVIEW, "slots": future_slots(1, days=5)})).json()
    assert re["interview"]["previous_interview_id"] == created["interview"]["id"]
    assert re["invitation"]["subject"].startswith("New interview times")
    assert (await client.get(f"/v1/i/{token}")).json()["status"] == "proposed"  # drafting changes nothing

    # Cancelling the new one before its invite was sent drafts nothing.
    res = (await client.post(f"/v1/interviews/{re['interview']['id']}/cancel", json={"reason": "Role paused"})).json()
    assert res["cancellation_draft"] is None and res["interview"]["status"] == "cancelled"
    assert (await client.post(f"/v1/interviews/{re['interview']['id']}/cancel", json={})).status_code == 409

    again = (await client.post(f"/v1/interviews/{created['interview']['id']}/reschedule",
                               json={**INTERVIEW, "slots": future_slots(1, days=5)})).json()
    await approve(client, again["invitation"])
    await run_send(session_factory, again["invitation"]["id"])
    old_view = (await client.get(f"/v1/i/{token}")).json()
    assert old_view["status"] == "rescheduled" and not old_view["can_respond"]


async def test_cancel_after_send_drafts_cancellation_never_sends_it(app, client, session_factory) -> None:
    s = await seed(client, session_factory, "iv5")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, created["invitation"])
    await run_send(session_factory, created["invitation"]["id"])
    app.state.arq_pool.enqueue_job.reset_mock()
    res = (await client.post(f"/v1/interviews/{created['interview']['id']}/cancel", json={})).json()
    draft = res["cancellation_draft"]
    assert draft["status"] == "draft" and draft["kind"] == "interview_cancellation"
    app.state.arq_pool.enqueue_job.assert_not_awaited()
    assert (await approve(client, draft)).status_code == 200


def test_a_cancellation_note_fits_where_the_person_stands() -> None:
    kw = dict(candidate_name="Rahul Iyer", role_title="Backend Engineer", organization="Talent Bridge", sender="Nisha", when="Tue 22 Dec, 09:00")
    _, hired = cm.cancellation_draft(**kw, standing="hired")
    assert "accepted the offer" in hired and "next steps" not in hired and "Tue 22 Dec, 09:00" in hired
    _, withdrew = cm.cancellation_draft(**kw, standing="withdrew")
    assert "withdrawn" in withdrew and "next steps" not in withdrew
    _, ended = cm.cancellation_draft(**kw, standing="reject")
    assert "next steps" not in ended and "sorry" in ended
    _, still = cm.cancellation_draft(**kw, standing="advance")
    assert "We'll be in touch about next steps." in still


async def test_candidate_says_none_work_creates_needs_you_item(client, session_factory) -> None:
    s = await seed(client, session_factory, "iv6")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, created["invitation"])
    await run_send(session_factory, created["invitation"]["id"])
    token = cm.derive_interview_token(UUID(created["invitation"]["id"]))
    view = (await client.post(f"/v1/i/{token}", json={"none_work": True, "note": "Travelling that week"})).json()
    assert view["said_none_work"] and not view["can_respond"]
    async with session_factory() as ss:
        item = (await ss.execute(select(AttentionItem).where(AttentionItem.reason == "interview_times_declined"))).scalar_one()
    assert item.context["kind"] == "interview_times"


async def test_recruiter_can_record_an_agreed_time(client, session_factory) -> None:
    s = await seed(client, session_factory, "iv7")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    slot = created["interview"]["slots"][0]["start"]
    res = (await client.post(f"/v1/interviews/{created['interview']['id']}/confirm", json={"slot_start": slot})).json()
    assert res["status"] == "confirmed" and res["confirmed_via"] == "recruiter"
    # The unsent invitation is withdrawn.
    messages = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()
    assert next(m for m in messages if m["kind"] == "interview_invitation")["status"] == "cancelled"
    assert (await client.post(f"/v1/interviews/{created['interview']['id']}/complete")).status_code == 409  # not started


# ------------------------------------------------------------------ feedback & notes


async def test_feedback_draft_privacy_submit_and_lock(client, session_factory) -> None:
    s = await seed(client, session_factory, "fb1")
    reqs = (await client.get(f"/v1/hiring-goals/{s['goal_id']}")).json()
    async with session_factory() as ss:
        req = (await ss.execute(select(Requirement).where(Requirement.hiring_goal_id == UUID(s["goal_id"])))).scalars().first()
    body = {"interview_type": "Technical", "ratings": [{"requirement_id": str(req.id), "name": "Python", "rating": 4}],
            "strengths": "Clear on asyncio.", "submit": False}
    draft = (await client.post(f"/v1/applications/{s['app_id']}/feedback", json=body)).json()
    assert draft["status"] == "draft" and draft["interviewer_name"] == "Rina Recruiter"
    bad = await client.put(f"/v1/feedback/{draft['id']}", json={**body, "submit": True})
    assert bad.status_code == 422 and "recommendation" in bad.json()["error"]["message"]
    done = (await client.put(f"/v1/feedback/{draft['id']}", json={**body, "recommendation": "recommend", "submit": True})).json()
    assert done["status"] == "submitted"
    assert (await client.put(f"/v1/feedback/{draft['id']}", json=body)).status_code == 409
    assert reqs  # the goal exists


async def test_feedback_rejects_another_candidates_interview(client, session_factory) -> None:
    s = await seed(client, session_factory, "fb2")
    other = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bo", "email": "bo@example.com"})).json()
    created = (await client.post(f"/v1/applications/{other['application_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    res = await client.post(f"/v1/applications/{s['app_id']}/feedback",
                            json={"interview_type": "Technical", "interview_id": created["interview"]["id"]})
    assert res.status_code == 422


async def test_assessment_compiles_conflicts_and_gaps(client, session_factory) -> None:
    s = await seed(client, session_factory, "fb3")
    async with session_factory() as ss:
        req = (await ss.execute(select(Requirement).where(Requirement.hiring_goal_id == UUID(s["goal_id"])))).scalars().first()
    for name, rating, rec in (("Ana", 4, "strongly_recommend"), ("Ben", 1, "do_not_recommend")):
        await client.post(f"/v1/applications/{s['app_id']}/feedback", json={
            "interviewer_name": name, "interview_type": "Technical", "recommendation": rec, "submit": True,
            "ratings": [{"requirement_id": str(req.id), "name": "Python", "rating": rating}], "concerns": f"{name} concern"})
    out = (await client.get(f"/v1/applications/{s['app_id']}/interview-assessment")).json()
    assert out["source"] == "compiled_from_feedback" and out["recommendation_conflict"]
    assert out["criteria"][0]["conflict"] and out["interviewers"] == ["Ana", "Ben"]
    assert any("disagree" in line for line in out["summary_lines"])
    assert {c["interviewer"] for c in out["concerns"]} == {"Ana", "Ben"}


async def test_notes_and_transcript_upload(client, session_factory) -> None:
    s = await seed(client, session_factory, "nt1")
    note = (await client.post(f"/v1/applications/{s['app_id']}/notes", json={"title": "Call", "body": "Talked about Go."})).json()
    assert note["source"] == "interviewer_entered"
    edited = (await client.patch(f"/v1/notes/{note['id']}", json={"title": "Call", "body": "Talked about Go and Rust."})).json()
    assert edited["updated_by"] == "Rina Recruiter"
    up = await client.post(f"/v1/applications/{s['app_id']}/notes/upload",
                           files={"file": ("call.vtt", b"WEBVTT\n\n00:00 Hello", "text/vtt")})
    assert up.status_code == 201 and up.json()["source"] == "uploaded" and up.json()["kind"] == "transcript"
    bad = await client.post(f"/v1/applications/{s['app_id']}/notes/upload", files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")})
    assert bad.status_code == 415
    binary = await client.post(f"/v1/applications/{s['app_id']}/notes/upload", files={"file": ("x.txt", b"a\x00b", "text/plain")})
    assert binary.status_code == 415


# ------------------------------------------------------------------ tenancy & erasure


async def test_other_workspace_sees_nothing(client, session_factory) -> None:
    s = await seed(client, session_factory, "tenA")
    await reject(client, s["app_id"])
    msg = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    fb = (await client.post(f"/v1/applications/{s['app_id']}/feedback", json={"interview_type": "Technical"})).json()
    note = (await client.post(f"/v1/applications/{s['app_id']}/notes", json={"title": "t", "body": "b"})).json()

    await register_user(client, email="intruder@tenb.example.com", organization_name="tenB")
    a = s["app_id"]
    for url in (f"/v1/applications/{a}/messages", f"/v1/applications/{a}/interviews", f"/v1/applications/{a}/feedback",
                f"/v1/applications/{a}/notes", f"/v1/applications/{a}/interview-assessment",
                f"/v1/interviews/{created['interview']['id']}/calendar.ics", f"/v1/hiring-goals/{s['goal_id']}/rejections"):
        assert (await client.get(url)).status_code == 404, url
    assert (await approve(client, msg)).status_code == 409
    assert (await client.patch(f"/v1/messages/{msg['id']}", json={"subject": "x", "body": "y"})).status_code == 404
    assert (await client.post(f"/v1/messages/{msg['id']}/cancel")).status_code == 404
    assert (await client.post(f"/v1/interviews/{created['interview']['id']}/cancel", json={})).status_code == 404
    assert (await client.put(f"/v1/feedback/{fb['id']}", json={"interview_type": "Technical"})).status_code == 404
    assert (await client.patch(f"/v1/notes/{note['id']}", json={"title": "x", "body": "y"})).status_code == 404
    assert (await client.post(f"/v1/applications/{a}/messages/rejection")).status_code == 404


async def test_erasure_covers_journey_data(client, session_factory) -> None:
    s = await seed(client, session_factory, "er1")
    await reject(client, s["app_id"])
    msg = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await client.post(f"/v1/applications/{s['app_id']}/feedback", json={"interview_type": "Technical", "strengths": "Asha was great",
                                                                           "recommendation": "recommend", "submit": True})
    await client.post(f"/v1/applications/{s['app_id']}/notes", json={"title": "Asha call", "body": "Asha said hello"})
    cand_id = (await client.get(f"/v1/applications/{s['app_id']}")).json()["candidate_id"]
    export = (await client.get(f"/v1/candidates/{cand_id}/export")).json()
    a0 = export["applications"][0]
    assert a0["messages"] and a0["interviews"] and a0["interview_feedback"] and a0["interview_notes"]
    res = await client.post(f"/v1/candidates/{cand_id}/erase", json={"confirm": True})
    assert res.status_code == 200, res.text
    async with session_factory() as ss:
        m = await ss.get(CandidateMessage, UUID(msg["id"]))
        i = await ss.get(Interview, UUID(created["interview"]["id"]))
        f = (await ss.execute(select(InterviewFeedback))).scalar_one()
        n = (await ss.execute(select(InterviewNote))).scalar_one()
    assert m.status == "cancelled" and m.recipient_email is None and m.body == "[erased]"
    assert i.status == "cancelled"
    assert f.strengths == "[erased]" and n.body == "[erased]" and n.title == "[erased]"
    provider = await run_send(session_factory, msg["id"])
    provider.send_email.assert_not_awaited()


# ------------------------------------------------------------------ pure rules


@pytest.mark.parametrize("current,target,ok", [
    ("draft", "proposed", True), ("draft", "confirmed", True), ("proposed", "confirmed", True),
    ("confirmed", "completed", True), ("proposed", "rescheduled", True), ("confirmed", "cancelled", True),
    ("draft", "completed", False), ("completed", "cancelled", False), ("cancelled", "proposed", False),
    ("rescheduled", "confirmed", False), ("draft", "rescheduled", False), ("proposed", "completed", False),
])
def test_state_machine(current, target, ok) -> None:
    if ok:
        iv.check_transition(current, target)
    else:
        with pytest.raises(DomainError):
            iv.check_transition(current, target)


def test_slot_parsing_uses_the_interview_time_zone_and_refuses_dst_gaps() -> None:
    tz = iv.validate_timezone("Asia/Kolkata")
    assert iv.parse_local_slot("2030-01-10T10:30", tz) == datetime(2030, 1, 10, 5, 0, tzinfo=UTC)
    ny = iv.validate_timezone("America/New_York")
    with pytest.raises(DomainError):
        iv.parse_local_slot("2030-03-10T02:30", ny)  # skipped by the spring clock change
    assert "IST" in iv.format_slot(datetime(2030, 1, 10, 5, 0, tzinfo=UTC), "Asia/Kolkata", 45)


def test_content_hash_binds_every_part() -> None:
    base = cm.content_hash("s", "b", "f")
    assert base != cm.content_hash("s2", "b", "f") != cm.content_hash("s", "b2", "f") != cm.content_hash("s", "b", "f2")


def test_consolidation_ignores_drafts_and_attributes_every_line() -> None:
    req = SimpleNamespace(id="r1", name="Python", importance="must_have")
    f = lambda name, rating, status="submitted", rec="recommend": SimpleNamespace(  # noqa: E731
        status=status, interviewer_name=name, recommendation=rec, strengths="", concerns="",
        ratings=[{"requirement_id": "r1", "name": "Python", "rating": rating, "note": ""}])
    out = consolidate([f("Ana", 4), f("Ben", 1, status="draft")], [req], {"r1": "absent"})
    assert out.feedback_count == 1 and out.interviewers == ["Ana"]
    assert out.criteria[0].resume_disagrees  # resume did not show it; interview rated it strong
    assert any("Ana: Strong" in line for line in out.summary_lines)
    assert out.summary_lines[0] == "Feedback from Ana: recommend."
    two = consolidate([f("Ana", 4), f("Ben", 4, rec="neutral")], [req])
    assert two.summary_lines[0] == "Feedback from 2 interviewers (Ana, Ben): recommend 1, neutral 1."
    empty = consolidate([], [req])
    assert empty.summary_lines == ["No interview feedback has been submitted yet."] and empty.missing_criteria == []


# ------------------------------------------------------------------ the Twin


async def ask(client, goal_id, text, selected=None):
    res = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat",
                            json={"content": text, **({"selected_candidate_id": selected} if selected else {})})
    assert res.status_code == 200, res.text
    body = res.json()
    msg = body["message"]
    return " ".join(b.get("content", "") for b in msg["blocks"] if b.get("type") == "text"), msg


async def test_twin_answers_journey_questions_from_the_record(client, session_factory) -> None:
    s = await seed(client, session_factory, "tw1")
    await client.post(f"/v1/applications/{s['app_id']}/decisions", json={"action": "advance", "reason": "Strong Python."})
    text, msg = await ask(client, s["goal_id"], "Which shortlisted candidates have not been contacted?")
    assert msg["intent"] == "journey" and "Asha Testcase" in text

    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    await approve(client, created["invitation"])
    await run_send(session_factory, created["invitation"]["id"])
    text, _ = await ask(client, s["goal_id"], "Which candidates are waiting for interview confirmation?")
    assert "Asha Testcase" in text and "Waiting for the candidate" in text
    text, _ = await ask(client, s["goal_id"], "Which shortlisted candidates have not been contacted?")
    assert "has been contacted" in text

    for name, rec in (("Ana", "strongly_recommend"), ("Ben", "do_not_recommend")):
        await client.post(f"/v1/applications/{s['app_id']}/feedback", json={
            "interviewer_name": name, "interview_type": "Technical", "recommendation": rec, "submit": True,
            "strengths": f"{name} liked the design"})
    text, _ = await ask(client, s["goal_id"], "Summarize the interview feedback for Asha")
    assert "Strength (Ana): Ana liked the design" in text and "not written by an interviewer" in text
    assert "Your decision: advance" in text
    text, _ = await ask(client, s["goal_id"], "Which candidates have conflicting interview assessments?")
    assert "Asha Testcase" in text and "disagree" in text


async def test_twin_never_schedules_or_sends(client, session_factory) -> None:
    s = await seed(client, session_factory, "tw2")
    text, msg = await ask(client, s["goal_id"], "Schedule an interview with Asha tomorrow")
    assert "don't contact candidates on my own" in text
    async with session_factory() as ss:
        assert (await ss.execute(select(Interview))).first() is None
        assert (await ss.execute(select(CandidateMessage))).first() is None


async def test_a_written_message_is_a_draft_until_approved(client, session_factory) -> None:
    s = await seed(client, session_factory, "gm1")
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages", json={"subject": "Quick question", "body": "Hi Asha, are you open to relocation?"})).json()
    assert draft["kind"] == "general" and draft["status"] == "draft"
    provider = await run_send(session_factory, draft["id"])
    provider.send_email.assert_not_awaited()  # not approved: nothing goes
    assert (await approve(client, draft)).status_code == 200
    provider = await run_send(session_factory, draft["id"])
    assert provider.send_email.await_args.kwargs["subject"] == "Quick question"


async def test_preview_creates_nothing_and_custom_text_is_what_gets_approved(client, session_factory) -> None:
    s = await seed(client, session_factory, "pv1")
    pv = (await client.get(f"/v1/applications/{s['app_id']}/messages/preview?kind=rejection")).json()
    assert pv["recipient_email"] == "asha@example.com" and "Hi Asha" in pv["body"]
    async with session_factory() as ss:
        assert (await ss.execute(select(CandidateMessage))).first() is None
    await reject(client, s["app_id"])
    msg = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection", json={"subject": pv["subject"], "body": "Hi Asha, short note."})).json()
    assert msg["body"] == "Hi Asha, short note." and msg["status"] == "draft"
    assert (await approve(client, msg)).status_code == 200
    # New text for an approved, unsent rejection clears the approval: it covered the old words.
    res = await client.post(f"/v1/applications/{s['app_id']}/messages/rejection", json={"body": "Different"})
    assert res.status_code == 201
    after = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]
    assert after["body"] == "Different" and after["status"] == "draft" and after["approved_at"] is None
    provider = await run_send(session_factory, msg["id"])  # the job queued at approval
    provider.send_email.assert_not_awaited()


def test_sender_name_cannot_break_the_from_header() -> None:
    from recruiter_ai.communication.email import format_from, sender_name

    assert format_from(sender_name("Acme"), "no-reply@recruiter-ai.example") == '"Acme Hiring" <no-reply@recruiter-ai.example>'
    evil = sender_name('Evil" <ceo@bank.example>\r\nBcc: x@y.example')
    assert '"' not in evil and "<" not in evil and "\n" not in evil
    assert format_from(evil, "Recruiter AI <no-reply@recruiter-ai.example>").endswith("<no-reply@recruiter-ai.example>")
    assert format_from(None, "no-reply@recruiter-ai.example") == "no-reply@recruiter-ai.example"
    assert sender_name("   ") is None


async def test_candidate_message_from_line_shows_the_company(client, session_factory) -> None:
    s = await seed(client, session_factory, "Northwind Traders")
    await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert draft["from_label"] == "Northwind Traders Hiring <no-reply@recruiter-ai.example>"
    await approve(client, draft)
    provider = await run_send(session_factory, draft["id"])
    assert provider.send_email.await_args.kwargs["from_name"] == "Northwind Traders Hiring"
