"""S2 (G-22, D20): a profile imported without a resume is read, not left unevaluated.

The document is labelled as self-reported, holds only what was imported (never
the recruiter's notes), and goes through the same pipeline: its quotes must be
found in it by the verifier like any resume's.
"""

from __future__ import annotations

import json

from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.sourcing import profile_document

QUOTE = "Built Python FastAPI services backed by PostgreSQL for payments."


def test_document_holds_only_imported_candidate_facts() -> None:
    text = profile_document.build(
        {
            "title": "Senior Backend Engineer",
            "company": "Northwind",
            "location": "Bengaluru",
            "skills": ["Python", "PostgreSQL"],
            "summary": f"{QUOTE}\n\n--- Recruiter Notes ---\nSeems keen, call on Friday",
            "raw": {"experience": [{"title": "Six years at payment companies"}]},  # a spreadsheet's experience column
        },
        name="Asha Synthetic",
        source="linkedin",
    )
    assert text.startswith("SELF-REPORTED PROFILE (imported from linkedin; not a resume)")
    assert "Senior Backend Engineer, Northwind (current)\nSix years at payment companies" in text
    assert QUOTE in text and "Skills: Python, PostgreSQL" in text
    assert "call on Friday" not in text and "Recruiter Notes" not in text


def test_nothing_to_read_is_not_invented() -> None:
    assert profile_document.build({"title": None, "skills": []}, name="Only A Name", source="linkedin") is None


async def _import(client, *, data: dict) -> tuple[dict, str]:
    await register_user(client, email="s2@profile.example.com", organization_name="ProfileCo")
    token = (
        await client.post("/v1/auth/extension/login", json={"email": "s2@profile.example.com", "password": "password123"})
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    goal = (
        await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"}, headers=headers)
    ).json()["id"]
    run = (
        await client.post(f"/v1/hiring-goals/{goal}/sourcing/runs", json={"sources": ["linkedin"]}, headers=headers)
    ).json()["id"]
    res = await client.post(f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import", headers=headers, data=data)
    assert res.status_code == 201, res.text
    return res.json(), goal


async def test_a_name_only_import_is_not_queued(client) -> None:
    body, _ = await _import(client, data={"source_platform": "linkedin", "candidate_name": "Only A Name"})
    assert body["status"] == "imported" and body["job_id"] is None


async def test_profile_document_goes_through_the_real_pipeline(client, session_factory, settings) -> None:
    from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import CandidateEvidence, ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    from recruiter_ai.twin.runtime import process_candidate_job

    body, goal_id = await _import(client, data={
        # D32: people found on LinkedIn or Naukri are held until they apply;
        # other self-reported details are still read (D20).
        "source_platform": "github", "candidate_name": "Asha Synthetic",
        "current_title": "Senior Backend Engineer", "current_company": "Northwind",
        "summary": QUOTE,
    })
    assert body["status"] == "processing"

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "published"
        role = (await session.execute(select(Role).where(Role.hiring_goal_id == goal.id))).scalar_one()
        role.function_label, role.function_confidence = "Software Engineering", "known"
        req = Requirement(organization_id=goal.organization_id, hiring_goal_id=goal.id, version=goal.requirements_version,
                          name="Python backend", description="Python backend services", importance="must_have",
                          type="skill", source="recruiter", confirmation_state="confirmed")
        session.add(req)
        await session.commit()
        req_key = None
        job = (await session.execute(select(CandidateProcessingJob))).scalar_one()
        artifact = await session.get(ResumeArtifact, job.resume_artifact_id)
        assert artifact.mime_type == "text/plain" and artifact.file_name == "Self-reported profile (github).txt"
        assert QUOTE in artifact.extracted_text

    class Scripted(FakeProvider):
        async def complete_json(self, *, schema_name, messages, **kwargs):
            nonlocal req_key
            if req_key is None:
                import re

                found = re.search(r"\b(R\d+)\b", json.dumps(messages))
                req_key = found.group(1) if found else "R1"
            outputs = {
                "ExtractResult": {
                    "candidate_name": "Asha Synthetic", "candidate_name_source_span": "Asha Synthetic",
                    "candidate_function_source_spans": ["Senior Backend Engineer"],
                    "spans": [{"requirement_key": req_key, "verbatim_text": QUOTE, "proposed_state": "supported"}],
                },
                "JudgeResult": {"judgments": [], "function_match": "known_match", "function_reason": "Same function."},
                "SynthesizeResult": {"decision_type": "promising", "reason": "Shown.", "next_action": "review"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }
            return json.dumps(outputs.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Scripted("gemini", {})})
    await process_candidate_job(
        session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), job.id, arq_pool=None
    )
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job.id)
        artifact = await session.get(ResumeArtifact, job.resume_artifact_id)
        app = await session.get(CandidateApplication, job.application_id)
        evidence = (await session.execute(
            select(CandidateEvidence).where(CandidateEvidence.application_id == app.id)
        )).scalars().all()
    assert artifact.parse_status == "success", (job.status, job.last_error_detail)
    assert app.current_decision_id is not None
    verified = [e for e in evidence if e.verified]
    assert any(e.verbatim_text == QUOTE for e in verified), [(e.verbatim_text, e.verified) for e in evidence]
