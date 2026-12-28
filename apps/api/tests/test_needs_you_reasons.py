"""Lists say WHY a candidate needs the recruiter, and name a person whose name
could not be read by the file they came from (recruiter simulation)."""

from __future__ import annotations

from uuid import uuid4

from tests.conftest import register_user
from tests.test_recruiter_control import _seed
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact


async def test_application_list_carries_the_attention_reason_and_resume_file(client, session_factory) -> None:
    s = await _seed(client, session_factory, "reasonsorg")
    async with session_factory() as session:
        app = await session.get(CandidateApplication, s["app_id"])
        (await session.get(Candidate, app.candidate_id)).name = None
        session.add(
            ResumeArtifact(
                id=uuid4(),
                organization_id=s["org_id"],
                candidate_id=app.candidate_id,
                application_id=app.id,
                s3_key="k",
                content_sha256=uuid4().hex,
                file_name="scan-2024.pdf",
                mime_type="application/pdf",
                parse_status="unreadable",
                extracted_text="",
            )
        )
        await session.commit()

    item = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json()[0]
    assert item["attention"] is True
    # An item that names its kind is preferred over a generic one.
    assert item["attention_kind"] == "screening_approval"
    assert item["attention_title"] == "Approve screening question"
    assert item["resume_status"] == "unreadable"
    assert item["resume_filename"] == "scan-2024.pdf"
    assert item["candidate"]["name"] is None  # never a made-up "Unknown Candidate"

    attention = (await client.get("/v1/attention")).json()
    assert {a["resume_filename"] for a in attention} == {"scan-2024.pdf"}

    # The candidate page reads the same fact, so it can say the resume could not
    # be read instead of "still reading".
    detail = (await client.get(f"/v1/applications/{s['app_id']}")).json()
    assert detail["resume_status"] == "unreadable"
    assert detail["resume_filename"] == item["resume_filename"]  # their page names them as the list does


async def test_reasons_are_tenant_scoped(client, session_factory) -> None:
    s = await _seed(client, session_factory, "reasonsowner")
    await register_user(client, email="x@reasonsintruder.example.com", organization_name="Intruder")
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).status_code == 404
    assert (await client.get("/v1/attention")).json() == []
