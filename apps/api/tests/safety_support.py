"""Shared pieces for the partner-safety tests: one synthetic person ready to be
read, a scripted model, and a scan of every text column for what they wrote."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID, uuid4

from docx import Document
from sqlalchemy import text as sql

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from recruiter_ai.infra.storage import store_file
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NAME = "Zerlina Quillfeather"
EMAIL = "zerlina.quillfeather@example.com"
QUOTE = "Built Python payment services at Contoso Data in production for five years."
RESUME_LINES = [NAME, EMAIL, "Backend Engineer, Contoso Data (2019 - 2025)", QUOTE]
# Any of these left in the database means the person is still there.
TRACES = ("Zerlina", "Quillfeather", "Contoso Data")


def docx_bytes(lines: list[str]) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@dataclass
class Reading:
    organization_id: UUID
    user_id: UUID
    goal_id: UUID
    requirement_id: UUID
    candidate_id: UUID
    application_id: UUID
    artifact_id: UUID
    job_id: UUID


async def make_reading(
    session_factory, *, content: bytes | None = None, mime: str = DOCX, file_name: str = "cv.docx", source: str = "manual",
) -> Reading:
    tag = uuid4().hex[:8]
    content = content if content is not None else docx_bytes([*RESUME_LINES, f"Ref {tag}"])
    async with session_factory() as session:
        org = Organization(id=uuid4(), name=f"safety {tag}")
        user = User(id=uuid4(), email=f"safety-{tag}@example.com", password_hash="!", name="Recruiter")
        session.add_all([org, user])
        await session.flush()
        session.add(Membership(organization_id=org.id, user_id=user.id, role="admin"))
        goal = HiringGoal(id=uuid4(), organization_id=org.id, created_by=user.id, title="Engineer",
                          description_raw="R.", status="published")
        session.add(goal)
        await session.flush()
        session.add(Role(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id,
                         function_label="Software Engineering", function_confidence="known"))
        req = Requirement(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, version=1, name="Python",
                          description="Python", importance="must_have", type="skill", source="recruiter",
                          confirmation_state="confirmed")
        session.add(req)
        await session.commit()
        ids = org.id, user.id, goal.id, req.id
    return await add_person(session_factory, *ids, content=content, mime=mime, file_name=file_name, source=source)


async def add_person(session_factory, org_id, user_id, goal_id, req_id, *, content: bytes, mime: str = DOCX,
                     file_name: str = "cv.docx", source: str = "manual") -> Reading:
    async with session_factory() as session:
        cand = Candidate(id=uuid4(), organization_id=org_id, name=None, email=None, source=source)
        session.add(cand)
        await session.flush()
        app = CandidateApplication(id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, candidate_id=cand.id,
                                   stage="applied", source=source)
        session.add(app)
        await session.flush()
        sha = hashlib.sha256(content).hexdigest()
        art = ResumeArtifact(id=uuid4(), organization_id=org_id, candidate_id=cand.id, application_id=app.id,
                             s3_key=await store_file(sha, content, organization_id=org_id), content_sha256=sha,
                             file_name=file_name, mime_type=mime, parse_status="pending")
        session.add(art)
        await session.flush()
        job = CandidateProcessingJob(id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app.id,
                                     resume_artifact_id=art.id, status="queued", current_stage="received")
        session.add(job)
        await session.commit()
        return Reading(org_id, user_id, goal_id, req_id, cand.id, app.id, art.id, job.id)


class ScriptedModel(FakeProvider):
    """Answers every task with something about the synthetic person. `during` is
    awaited while a call is in flight, so a test can act in the middle of it."""

    def __init__(self, during: Callable[[str], Awaitable[None]] | None = None, *, state: str = "unknown") -> None:
        super().__init__("gemini", {})
        self.during = during
        self.state = state
        self.calls: list[str] = []

    async def complete_json(self, *, schema_name, **kwargs):
        self.calls.append(schema_name)
        if self.during is not None:
            await self.during(schema_name)
        judged = {"requirement_key": "R1", "requirement_name": "Python", "state": self.state,
                  "reason": f"{NAME} worked at Contoso Data."}
        return json.dumps({
            "ExtractResult": {
                "candidate_name": NAME, "candidate_name_source_span": NAME, "candidate_email": EMAIL,
                "candidate_function_source_spans": ["Backend Engineer, Contoso Data"],
                "spans": [{"requirement_key": "R1", "requirement_name": "Python", "verbatim_text": QUOTE,
                           "proposed_state": "partially_supported"}],
            },
            "JudgeResult": {"judgments": [judged], "function_match": "known_match", "function_reason": "x"},
            "SynthesizeResult": {"decision_type": "needs_investigation", "reason": f"{NAME} is unclear.", "next_action": "x"},
            "PlanInvestigationResult": {"investigate": True, "reason": "x"},
            "PlanScreeningResult": {"purpose": "Python at Contoso Data",
                                    "first_question": "Which Python services did you build at Contoso Data?",
                                    "target_requirement_key": "R1", "reason": "Contoso Data is unclear."},
            "ExtractScreeningEvidenceResult": {
                "evidence_spans": [{"requirement_key": "R1", "requirement_name": "Python",
                                    "verbatim_text": "I ran Python at Contoso Data", "proposed_state": "supported"}],
                "function_evidence": None},
        }.get(schema_name, {}))


def gateways(settings, model: FakeProvider, session_factory=None):
    return (build_gateway(settings, {"gemini": model}, session_factory=session_factory),
            EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"))


async def erase(session_factory, r: Reading) -> None:
    from recruiter_ai.domain.erasure import erase_candidate
    from recruiter_ai.infra.storage import delete_file

    async with session_factory() as session:
        await erase_candidate(session, organization_id=r.organization_id, candidate_id=r.candidate_id,
                              actor_user_id=r.user_id, delete_file=delete_file)
        await session.commit()


async def traces_left(session_factory, words: tuple[str, ...] = TRACES) -> list[str]:
    """table.column for every text or JSON column that still holds one of the words."""
    found = []
    async with session_factory() as session:
        cols = (await session.execute(sql(
            "select table_name, column_name from information_schema.columns where table_schema='public' "
            "and data_type in ('text','character varying','jsonb','json','USER-DEFINED') and table_name <> 'alembic_version' "
            "and udt_name <> 'vector'"
        ))).all()
        for table, column in cols:
            where = " or ".join(f'"{column}"::text ilike :w{i}' for i in range(len(words)))
            hit = (await session.execute(sql(f'select 1 from "{table}" where {where} limit 1'),
                                         {f"w{i}": f"%{w}%" for i, w in enumerate(words)})).first()
            if hit is not None:
                found.append(f"{table}.{column}")
    return found
