import pytest
from httpx import AsyncClient
from uuid import uuid4
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.enums import PublicJobStatus, CandidateSource


async def test_publish_public_job(
    client: AsyncClient,
    session: AsyncSession,
    auth_headers: dict[str, str],
):
    # A. test_create_hiring_goal
    resp = await client.post(
        "/v1/hiring-goals",
        headers=auth_headers,
        json={"title": "Senior Engineer", "description_raw": "Build stuff", "target_hires": 1},
    )
    assert resp.status_code == 201
    goal_id = resp.json()["id"]

    # Manually transition to job_drafted before confirming
    async with session.begin():
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_drafted"

    # (Skip twin proposes reqs for speed in this basic integration test, simulate confirmation)
    custom_form = [
        {"id": "phone_q", "type": "short_text", "label": "Phone Number", "required": True},
        {"id": "years_exp", "type": "number", "label": "Years Experience", "required": False},
    ]
    resp = await client.post(
        f"/v1/hiring-goals/{goal_id}/public-job/confirm",
        headers=auth_headers,
        json={"application_form": custom_form},
    )
    assert resp.status_code == 200

    # Manually transition to evaluation_confirmed before publishing
    async with session.begin():
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "evaluation_confirmed"

    # The role must have a function before it can go live.
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/publish", headers=auth_headers)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "role_function_required"
    resp = await client.put(f"/v1/hiring-goals/{goal_id}/function", headers=auth_headers, json={"function_label": "Software Engineering"})
    assert resp.status_code == 200 and resp.json()["role"]["function_decided"]

    # ...and at least one must-have: without one the Twin would recommend everyone.
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/publish", headers=auth_headers)
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "must_have_required"
    from tests.conftest import add_must_have
    await add_must_have(client, goal_id, headers=auth_headers)

    # J. test_publish_public_job
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/publish", headers=auth_headers)
    assert resp.status_code == 201
    pj = resp.json()["public_job"]
    assert pj["public_title"] == "Senior Engineer"
    assert pj["slug"].startswith("senior-engineer-")
    assert pj["status"] == "published"
    assert pj["application_form"] == custom_form
    slug = pj["slug"]

    # K. test_public_job_exposes_only_safe_info
    resp = await client.get(f"/v1/public/jobs/{slug}")
    assert resp.status_code == 200
    public_view = resp.json()
    assert public_view["public_title"] == "Senior Engineer"
    assert public_view["application_form"] == custom_form
    assert "id" not in public_view
    assert "hiring_goal_id" not in public_view
    assert "requirements" not in public_view
    assert "evidence" not in public_view
    assert "judgment" not in public_view
    assert "eligibility" not in public_view
    assert "twin_run" not in public_view
    assert "investigation" not in public_view
    assert "attention" not in public_view
    assert "Must have" not in str(public_view)
    assert "Nice to have" not in str(public_view)

    # L, M, N. test_public_candidate_submits_application
    import io
    import json
    pdf_bytes = b"%PDF-1.4 mock resume content"
    files = {"resume": ("resume.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    data = {
        "name": "Alice Candidate",
        "email": "alice@example.com",
        "phone": "+12025550123",
        "linkedin_url": "https://linkedin.com/in/alice-sample-000",
        "answers": json.dumps({"years_exp": 5}),
    }

    resp = await client.post(f"/v1/public/jobs/{slug}/apply", data=data, files=files)
    assert resp.status_code == 201
    assert resp.json() == {"message": "Application received."}

    # Verify candidate creation
    result = await session.execute(
        select(Candidate).where(Candidate.email == "alice@example.com")
    )
    candidate = result.scalar_one()
    assert candidate.name == "Alice Candidate"
    assert candidate.source == CandidateSource.PUBLIC_APPLICATION.value
    assert candidate.normalized_profile.get("phone") == "+12025550123"
    assert candidate.normalized_profile.get("linkedin_url") == "https://linkedin.com/in/alice-sample-000"
    assert candidate.normalized_profile.get("custom_answers") == {"years_exp": 5}

    # Q. test_duplicate_submission_handled
    resp = await client.post(f"/v1/public/jobs/{slug}/apply", data=data, files=files)
    assert resp.status_code == 201  # Idempotent response
    assert resp.json() == {"message": "Application received."}

    result = await session.execute(
        select(Candidate).where(Candidate.email == "alice@example.com")
    )
    assert len(result.scalars().all()) == 1

    # R. test_closed_job_rejects_applications
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/close", headers=auth_headers, json={"outcome": "stopped", "reason": "Budget cut", "acknowledge_loose_ends": True})
    assert resp.status_code == 200

    data = {"name": "Bob Candidate", "email": "bob@example.com"}
    resp = await client.post(f"/v1/public/jobs/{slug}/apply", data=data, files=files)
    assert resp.status_code == 410
    assert "no longer accepting" in resp.json()["error"]["message"].lower()

    # S. test_existing_apps_intact_after_close
    result = await session.execute(
        select(CandidateApplication).where(CandidateApplication.hiring_goal_id == goal_id)
    )
    assert len(result.scalars().all()) == 1
