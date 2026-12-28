"""G-29: a resume whose verified email matches another candidate in the same
organization raises a "possible duplicate" item; nothing is merged."""

from __future__ import annotations

import hashlib
import io
import json
from uuid import uuid4

from docx import Document
from sqlalchemy import select

from recruiter_ai.domain.candidates import email_hash
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.user import User
from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from recruiter_ai.infra.storage import store_file
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.twin.runtime import process_candidate_job

EMAIL = "asha.synthetic@example.com"


class Extracts(FakeProvider):
    async def complete_json(self, *, schema_name, **kwargs):
        return json.dumps({
            "ExtractResult": {"spans": [], "candidate_email": EMAIL, "candidate_function_source_spans": []},
            "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": "x"},
            "SynthesizeResult": {"decision_type": "needs_investigation", "reason": "x", "next_action": "x"},
            "PlanInvestigationResult": {"investigate": False, "reason": "x"},
        }.get(schema_name, {}))


async def _setup(session_factory, tmp_path, monkeypatch, *, existing_email: str | None):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    async with session_factory() as session:
        org = Organization(id=uuid4(), name=f"dup {uuid4().hex[:6]}")
        user = User(id=uuid4(), email=f"r-{uuid4().hex[:6]}@example.com", password_hash="!", name="R")
        session.add_all([org, user])
        await session.flush()
        goal = HiringGoal(id=uuid4(), organization_id=org.id, created_by=user.id, title="Engineer", description_raw="R.", status="published")
        session.add(goal)
        await session.flush()
        session.add(Role(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, function_label="Software Engineering", function_confidence="known"))
        session.add(Requirement(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, version=1, name="Python", description="Python",
                                importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed"))
        existing = None
        if existing_email:
            existing = Candidate(id=uuid4(), organization_id=org.id, name="Asha (applied earlier)", email=existing_email,
                                 email_hash=email_hash(existing_email), source="manual")
            session.add(existing)
            await session.flush()
            session.add(CandidateApplication(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, candidate_id=existing.id, stage="applied", source="manual"))
        new = Candidate(id=uuid4(), organization_id=org.id, name="Uploaded resume", email=None, source="upload")
        session.add(new)
        await session.flush()
        app = CandidateApplication(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, candidate_id=new.id, stage="applied", source="upload")
        session.add(app)
        await session.flush()
        doc = Document()
        doc.add_paragraph(f"Asha Synthetic, {EMAIL}. Software Engineer building Python services for five years.")
        buf = io.BytesIO()
        doc.save(buf)
        sha = hashlib.sha256(buf.getvalue()).hexdigest()
        key = await store_file(sha, buf.getvalue(), organization_id=org.id)
        art = ResumeArtifact(id=uuid4(), organization_id=org.id, candidate_id=new.id, application_id=app.id, s3_key=key, content_sha256=sha,
                             file_name="cv.docx", mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", parse_status="pending")
        session.add(art)
        await session.flush()
        job = CandidateProcessingJob(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, application_id=app.id,
                                     resume_artifact_id=art.id, status="queued", current_stage="received")
        session.add(job)
        await session.commit()
        return job.id, new.id, app.id, existing.id if existing else None


async def _run(settings, session_factory, job_id) -> None:
    llm = build_gateway(settings, {"gemini": Extracts("gemini", {})})
    await process_candidate_job(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), job_id)


async def test_matching_email_is_flagged_not_merged(settings, session_factory, tmp_path, monkeypatch) -> None:
    job_id, new_id, app_id, existing_id = await _setup(session_factory, tmp_path, monkeypatch, existing_email=EMAIL.upper())
    await _run(settings, session_factory, job_id)
    async with session_factory() as session:
        new = await session.get(Candidate, new_id)
        existing = await session.get(Candidate, existing_id)
        items = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == app_id))).scalars().all()
    assert new.email == EMAIL and new.email_hash is None  # hash stays with the existing candidate
    assert existing is not None  # not merged or deleted
    [dup] = [i for i in items if i.reason == "possible_duplicate"]
    assert dup.context["other_candidate_id"] == str(existing_id) and dup.status == "open"


async def test_unique_email_claims_its_hash(settings, session_factory, tmp_path, monkeypatch) -> None:
    job_id, new_id, app_id, _ = await _setup(session_factory, tmp_path, monkeypatch, existing_email=None)
    await _run(settings, session_factory, job_id)
    async with session_factory() as session:
        new = await session.get(Candidate, new_id)
        items = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == app_id, AttentionItem.reason == "possible_duplicate"))).scalars().all()
    assert new.email == EMAIL and new.email_hash == email_hash(EMAIL)
    assert items == []
