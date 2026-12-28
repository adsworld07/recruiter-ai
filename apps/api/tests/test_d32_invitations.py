"""D32: people added without a resume are held, and invitations to apply.

Invariants under test:
- Someone found on LinkedIn or Naukri and added without a resume is held ("Not yet applied"):
  no processing job, no lane, no judgment, no attention item.
- The invitation goes out only through the approval of its exact recipient and
  content; its link completes the SAME application, which then is read.
- Nobody is contacted on import; nothing is sent while the job page is unpublished.
"""

from __future__ import annotations

import io
import json
import secrets
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

from sqlalchemy import func, select

from tests.conftest import register_user
from recruiter_ai.communication import message_tasks
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.models.public_job import PublicJob

PROFILE = {
    "source_platform": "linkedin",
    "candidate_name": "Asha Synthetic",
    "profile_url": "https://www.linkedin.com/in/asha-synthetic",
    "current_title": "Senior Backend Engineer",
    "current_company": "Northwind",
    "location": "Pune",
    "skills": "Python, PostgreSQL",
    "summary": "Builds payment services in Python.",
}


async def setup(client, session_factory, *, publish_page: bool = True) -> dict:
    user = await register_user(client, email="r@d32.example.com", organization_name="D32 Co", name="Rina Recruiter")
    token = (
        await client.post("/v1/auth/extension/login", json={"email": "r@d32.example.com", "password": "password123"})
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    goal_id = (
        await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"}, headers=headers)
    ).json()["id"]
    slug = f"backend-engineer-{secrets.token_hex(3)}"
    async with session_factory() as s:
        goal = await s.get(HiringGoal, UUID(goal_id))
        goal.status = "published"
        s.add(Requirement(
            organization_id=goal.organization_id, hiring_goal_id=goal.id, version=goal.requirements_version,
            name="Python backend", description="Python backend services", importance="must_have", type="skill",
            source="recruiter", confirmation_state="confirmed",
        ))
        s.add(PublicJob(
            organization_id=goal.organization_id, hiring_goal_id=goal.id, slug=slug, public_token=secrets.token_hex(16),
            public_title="Backend Engineer", public_description="Build payment services.",
            status="published" if publish_page else "draft",
        ))
        await s.commit()
    run_id = (
        await client.post(f"/v1/hiring-goals/{goal_id}/sourcing/runs", json={"sources": ["linkedin"]}, headers=headers)
    ).json()["id"]
    return {"headers": headers, "goal_id": goal_id, "run_id": run_id, "slug": slug, "org_id": user["organization_id"]}


async def add_without_resume(client, ctx, **extra) -> dict:
    res = await client.post(
        f"/v1/hiring-goals/{ctx['goal_id']}/sourcing/runs/{ctx['run_id']}/import",
        headers=ctx["headers"], data={**PROFILE, **extra},
    )
    assert res.status_code == 201, res.text
    return res.json()


async def count(session_factory, model) -> int:
    async with session_factory() as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar_one()


# ─── Adding without a resume holds the person until they apply ───────────────


async def test_someone_added_without_a_resume_is_held_not_read(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    body = await add_without_resume(client, ctx)
    assert body["held"] is True and body["job_id"] is None and body["status"] == "imported"
    async with session_factory() as s:
        app = await s.get(CandidateApplication, UUID(body["application_id"]))
        assert app.stage == "sourced"
        assert (await s.execute(select(CandidateProcessingJob))).scalars().all() == []
        assert (await s.execute(select(AttentionItem))).scalars().all() == []
        assert (await s.execute(select(CandidateMessage))).scalars().all() == []  # nobody contacted
    listed = (await client.get(f"/v1/hiring-goals/{ctx['goal_id']}/applications", headers=ctx["headers"])).json()
    row = next(r for r in listed if r["application_id"] == body["application_id"])
    assert row["stage_label"] == "Not yet applied" and row["shortlisting_status"] == "not_applied"
    assert row["invitation_state"] == "not_invited" and row["lane"] is None and row["judgment"] is None


async def test_there_is_no_way_to_send_a_profile_page_to_be_read(app, client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    assert not [r for r in app.openapi()["paths"] if "page-read" in r]
    res = await client.post(f"/v1/hiring-goals/{ctx['goal_id']}/sourcing/page-read", headers=ctx["headers"], data=PROFILE)
    assert res.status_code == 404
    body = await add_without_resume(client, ctx, raw_profile_data='{"profile": {"experience": []}}')
    async with session_factory() as s:
        app_row = await s.get(CandidateApplication, UUID(body["application_id"]))
        assert "raw" not in (await s.get(Candidate, app_row.candidate_id)).normalized_profile


async def test_someone_added_with_their_resume_is_read(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    pdf = io.BytesIO(b"%PDF-1.4 a real resume")
    res = await client.post(
        f"/v1/hiring-goals/{ctx['goal_id']}/sourcing/runs/{ctx['run_id']}/import", headers=ctx["headers"],
        data=PROFILE, files={"resume_file": ("cv.pdf", pdf, "application/pdf")},
    )
    assert res.status_code == 201 and res.json()["status"] == "processing" and res.json()["held"] is False


# ─── The invitation: drafted, approved, sent, applied ────────────────────────


async def test_invitation_needs_an_email_and_is_never_sent_without_approval(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    app_id = (await add_without_resume(client, ctx))["application_id"]
    view = (await client.get(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"])).json()
    assert view["held"] and view["can_invite"] and view["message"] is None
    assert "LinkedIn" in view["preview"]["body"] and "Why you're receiving this" in view["preview"]["fixed_block"]

    res = await client.post(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"], json={})
    assert res.status_code == 409 and "email" in json.dumps(res.json()).lower()
    res = await client.post(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"], json={"email": "not-an-email"})
    assert res.status_code == 422

    msg = (await client.post(
        f"/v1/applications/{app_id}/invitation", headers=ctx["headers"], json={"email": "Asha@Example.com"},
    )).json()
    assert msg["kind"] == "apply_invitation" and msg["status"] == "draft" and msg["recipient_email"] == "asha@example.com"
    async with session_factory() as s:
        cand = (await s.execute(select(Candidate))).scalar_one()
        assert cand.email == "asha@example.com" and cand.email_hash  # the typed email is recorded

    # A draft is never sent: the send task refuses anything not approved.
    provider = SimpleNamespace(send_email=AsyncMock())
    await message_tasks.send_candidate_message({"session_factory": session_factory, "email_provider": provider}, UUID(msg["id"]))
    provider.send_email.assert_not_called()


async def test_approved_invitation_links_back_to_the_same_application(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    app_id = (await add_without_resume(client, ctx, candidate_email="asha@example.com"))["application_id"]
    msg = (await client.post(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"], json={})).json()

    # Approval binds to the exact text: a stale hash is refused.
    stale = await client.post("/v1/messages/approve", headers=ctx["headers"], json={"items": [
        {"message_id": msg["id"], "recipient_email": msg["recipient_email"], "content_hash": "0" * 64}]})
    assert stale.status_code == 409
    ok = await client.post("/v1/messages/approve", headers=ctx["headers"], json={"items": [
        {"message_id": msg["id"], "recipient_email": msg["recipient_email"], "content_hash": msg["content_hash"]}]})
    assert ok.status_code == 200, ok.text

    provider = SimpleNamespace(send_email=AsyncMock())
    await message_tasks.send_candidate_message({"session_factory": session_factory, "email_provider": provider}, UUID(msg["id"]))
    sent = provider.send_email.call_args.kwargs
    assert sent["to_email"] == "asha@example.com"
    assert f"/jobs/{ctx['slug']}?invite=" in sent["text"] and "&src=linkedin" in sent["text"]
    assert "View the role and apply" in sent["text"] and "Why you're receiving this" in sent["text"]
    token = sent["text"].split("?invite=")[1].split("&")[0]

    listed = (await client.get(f"/v1/hiring-goals/{ctx['goal_id']}/applications", headers=ctx["headers"])).json()
    assert listed[0]["invitation_state"] == "sent"

    # Added without a resume, so there is no resume on file: the link alone is not an application (D35).
    assert (await client.get(f"/v1/public/jobs/{ctx['slug']}/invitation/{token}")).json()["resume_on_file"] is False
    no_resume = await client.post(
        f"/v1/public/jobs/{ctx['slug']}/apply",
        data={"name": "Asha Synthetic", "email": "asha.personal@example.com", "invite": token},
    )
    assert no_resume.status_code == 422

    # They apply through the link, even with a different email: the SAME application is completed and read.
    res = await client.post(
        f"/v1/public/jobs/{ctx['slug']}/apply",
        data={"name": "Asha Synthetic", "email": "asha.personal@example.com", "invite": token},
        files={"resume": ("cv.pdf", io.BytesIO(b"%PDF-1.4 asha"), "application/pdf")},
    )
    assert res.status_code == 201, res.text
    async with session_factory() as s:
        apps = (await s.execute(select(CandidateApplication))).scalars().all()
        assert len(apps) == 1 and apps[0].stage == "applied" and str(apps[0].id) == app_id
        assert apps[0].channel == "linkedin"
        jobs = (await s.execute(select(CandidateProcessingJob))).scalars().all()
        assert len(jobs) == 1 and str(jobs[0].application_id) == app_id
    # Clicking the link again does nothing more.
    await client.post(
        f"/v1/public/jobs/{ctx['slug']}/apply",
        data={"name": "Asha Synthetic", "email": "asha.personal@example.com", "invite": token},
        files={"resume": ("cv.pdf", io.BytesIO(b"%PDF-1.4 asha"), "application/pdf")},
    )
    assert await count(session_factory, CandidateProcessingJob) == 1

    # Once they've applied, there's nothing to invite them to.
    view = (await client.get(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"])).json()
    assert view["held"] is False and view["can_invite"] is False


async def test_applying_from_the_job_page_with_the_same_email_completes_the_held_application(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    app_id = (await add_without_resume(client, ctx, candidate_email="asha@example.com"))["application_id"]
    res = await client.post(
        f"/v1/public/jobs/{ctx['slug']}/apply", data={"name": "Asha Synthetic", "email": "asha@example.com"},
        files={"resume": ("cv.pdf", io.BytesIO(b"%PDF-1.4 asha"), "application/pdf")},
    )
    assert res.status_code == 201
    async with session_factory() as s:
        apps = (await s.execute(select(CandidateApplication))).scalars().all()
        assert len(apps) == 1 and str(apps[0].id) == app_id and apps[0].stage == "applied"
        assert await s.scalar(select(func.count()).select_from(CandidateProcessingJob)) == 1


async def test_an_unknown_invite_token_is_an_ordinary_application(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    await add_without_resume(client, ctx, candidate_email="asha@example.com")
    res = await client.post(
        f"/v1/public/jobs/{ctx['slug']}/apply",
        data={"name": "Ben Other", "email": "ben@example.com", "invite": "f" * 32},
        files={"resume": ("cv.pdf", io.BytesIO(b"%PDF-1.4 ben"), "application/pdf")},
    )
    assert res.status_code == 201
    async with session_factory() as s:
        stages = sorted(a.stage for a in (await s.execute(select(CandidateApplication))).scalars().all())
        assert stages == ["applied", "sourced"]  # Asha is still waiting; Ben applied on his own


async def test_no_invitation_while_the_job_page_is_unpublished(client, session_factory) -> None:
    ctx = await setup(client, session_factory, publish_page=False)
    app_id = (await add_without_resume(client, ctx, candidate_email="asha@example.com"))["application_id"]
    view = (await client.get(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"])).json()
    assert view["can_invite"] is False and "isn't published" in view["reason"]
    res = await client.post(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"], json={})
    assert res.status_code == 409


async def test_an_invitation_approved_before_the_page_closed_is_not_sent(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    app_id = (await add_without_resume(client, ctx, candidate_email="asha@example.com"))["application_id"]
    msg = (await client.post(f"/v1/applications/{app_id}/invitation", headers=ctx["headers"], json={})).json()
    await client.post("/v1/messages/approve", headers=ctx["headers"], json={"items": [
        {"message_id": msg["id"], "recipient_email": msg["recipient_email"], "content_hash": msg["content_hash"]}]})
    async with session_factory() as s:
        pj = (await s.execute(select(PublicJob))).scalar_one()
        pj.status = "closed"
        await s.commit()
    provider = SimpleNamespace(send_email=AsyncMock())
    await message_tasks.send_candidate_message({"session_factory": session_factory, "email_provider": provider}, UUID(msg["id"]))
    provider.send_email.assert_not_called()
    async with session_factory() as s:
        row = await s.get(CandidateMessage, UUID(msg["id"]))
        assert row.status == cm.MessageStatus.FAILED.value and "not sent" in row.error_detail


async def test_a_recruiter_uploaded_resume_ends_the_hold(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    app_id = (await add_without_resume(client, ctx))["application_id"]
    res = await client.post(
        f"/v1/applications/{app_id}/resume", headers=ctx["headers"],
        files={"file": ("cv.pdf", io.BytesIO(b"%PDF-1.4 asha"), "application/pdf")},
    )
    assert res.status_code in (200, 201), res.text
    async with session_factory() as s:
        assert (await s.get(CandidateApplication, UUID(app_id))).stage == "applied"


async def test_the_same_person_can_be_added_to_a_second_search(client, session_factory) -> None:
    """Founder report: adding someone already in one search to another said
    "Added" but they never appeared there. The extension's retry key named the
    person, not the search, and the server replayed the first search's import."""
    ctx = await setup(client, session_factory)
    first = await add_without_resume(client, ctx, idempotency_key="sourcing_linkedin_same-person")
    # A plain retry into the same search is still a replay.
    again = await add_without_resume(client, ctx, idempotency_key="sourcing_linkedin_same-person")
    assert again["application_id"] == first["application_id"]

    second_goal = (
        await client.post("/v1/hiring-goals", json={"title": "Data Engineer", "description_raw": "x"}, headers=ctx["headers"])
    ).json()["id"]
    run2 = (
        await client.post(f"/v1/hiring-goals/{second_goal}/sourcing/runs", json={"sources": ["linkedin"]}, headers=ctx["headers"])
    ).json()["id"]
    res = await client.post(
        f"/v1/hiring-goals/{second_goal}/sourcing/runs/{run2}/import",
        headers=ctx["headers"], data={**PROFILE, "idempotency_key": "sourcing_linkedin_same-person"},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["application_id"] != first["application_id"]
    assert body["candidate_id"] == first["candidate_id"]  # one person, two searches
    async with session_factory() as s:
        app = await s.get(CandidateApplication, UUID(body["application_id"]))
        assert str(app.hiring_goal_id) == second_goal and app.stage == "sourced"
    listed = (await client.get(f"/v1/hiring-goals/{second_goal}/applications", headers=ctx["headers"])).json()
    assert [r["application_id"] for r in listed] == [body["application_id"]]
