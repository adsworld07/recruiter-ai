"""Shared set-up for the G1 tests (interview evidence -> judgment).

A real candidate is read through the real pipeline (`process_candidate_job`)
with a deterministic scripted model, so the tests exercise the product's own
verification, contracts, eligibility and lanes. This module depends on nothing
G1 added, so the resume-only golden snapshot can be produced on the commit
before G1 and compared after it (test_resume_only_is_byte_identical).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from recruiter_ai.infra.storage import store_file
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider

REQUIREMENTS = [
    # (key, name, description, importance, type)
    ("python", "Python backend services", "Has built and run backend services in Python.", "must_have", "skill"),
    ("kubernetes", "Kubernetes", "Has operated workloads on Kubernetes.", "must_have", "skill"),
    ("mentoring", "Mentoring", "Has mentored other engineers.", "nice_to_have", "experience"),
]

RESUME = """Asha Testcase
Pune | asha.testcase@example.com | +91 98765 43210

Experience
Senior Backend Engineer | Fernhill Payments | 2020 - Present
- Built and ran the parcel tracker in Python, used by 40 depots across the nation.
- Mentored 3 engineers in a weekly study circle.

Skills
Python, PostgreSQL, Redis
"""

DENIAL = re.compile(r"\b(?:have not|has not|haven['’]t|never|did not|didn['’]t|no experience|not used)\b", re.IGNORECASE)


def _keywords(name: str) -> set[str]:
    stop = {"has", "and", "the", "with", "backend", "services", "other"}
    return {w[:6] for w in re.findall(r"[a-z][a-z0-9.+#-]{3,}", name.lower()) if w not in stop}


def _mentions(words: set[str], text: str) -> bool:
    return bool(words & {w[:6] for w in re.findall(r"[a-z][a-z0-9.+#-]{3,}", text.lower())})


def _requirement_lines(text: str) -> list[tuple[str, str]]:
    return re.findall(r"^- (R\d+): (.+?) \((?:must_have|preferred|nice_to_have)\)", text, re.MULTILINE)


class ScriptedModel(FakeProvider):
    """A keyword reader, deterministic. It proposes; the product decides.

    Extraction quotes resume bullets that share a word with a requirement.
    The judge reads every verified quote labelled for a requirement (whatever
    the source label), "contradicted" when every quote denies, otherwise
    "supported", and "unknown" when it has none. Every input is kept.
    """

    def __init__(self, brief: list[dict[str, Any]] | None = None) -> None:
        super().__init__("gemini", {})
        self.inputs: list[tuple[str, str]] = []
        self.brief = brief or []  # what the "model" points to in a transcript (G1 tests)
        self.screening: list[dict[str, Any]] = []  # spans it proposes from a screening answer
        self.question: str | None = None  # a screening question it plans for an open must-have (off by default)

    async def complete_json(self, *, schema_name, **kwargs):
        text = "\n".join(m.get("content", "") for m in kwargs.get("messages", []))
        self.inputs.append((schema_name, kwargs.get("system", "") + "\n" + text))
        handler = getattr(self, f"_{schema_name}", None)
        return json.dumps(handler(text) if handler else {})

    def _ExtractResult(self, text: str) -> dict[str, Any]:
        resume = text.split("Resume:\n", 1)[1] if "Resume:\n" in text else text
        bullets = [line[2:].strip() for line in resume.splitlines() if line.startswith("- ")]
        spans = []
        for key, name in _requirement_lines(text):
            words = _keywords(name)
            for b in [b for b in bullets if _mentions(words, b)][:2]:
                state = "contradicted" if DENIAL.search(b) else "supported"
                spans.append({"requirement_key": key, "verbatim_text": b, "proposed_state": state})
        titles = [line.split(" | ")[0].strip() for line in resume.splitlines() if " | " in line and "Engineer" in line]
        return {"spans": spans, "candidate_function_source_spans": titles[:1]}

    def _JudgeResult(self, text: str) -> dict[str, Any]:
        quotes: dict[str, list[str]] = {}
        for key, quote in re.findall(r"Requirement (R\d+)\)?:\nSource: \w+\nQuote: (.+)", text):
            quotes.setdefault(key, []).append(quote)
        judgments = []
        for key, _name in _requirement_lines(text):
            q = quotes.get(key, [])
            state = "unknown" if not q else ("contradicted" if all(DENIAL.search(x) for x in q) else "supported")
            judgments.append({"requirement_key": key, "state": state, "reason": "scripted"})
        return {"function_match": "known_match", "function_reason": "scripted", "judgments": judgments}

    def _SecondOpinionResult(self, text: str) -> dict[str, Any]:
        return {}

    def _SynthesizeResult(self, text: str) -> dict[str, Any]:
        return {"decision_type": "promising", "reason": "", "next_action": "review"}

    def _PlanInvestigationResult(self, text: str) -> dict[str, Any]:
        return {"investigate": False, "reason": "scripted"}

    def _PlanScreeningResult(self, text: str) -> dict[str, Any]:
        return {"purpose": "", "first_question": self.question, "reason": "scripted"}

    def _SemanticChunkingResult(self, text: str) -> dict[str, Any]:
        return {"chunks": []}

    def _ExtractScreeningEvidenceResult(self, text: str) -> dict[str, Any]:
        return {"evidence_spans": self.screening, "function_evidence": None}

    def _BriefResult(self, text: str) -> dict[str, Any]:
        return {"items": self.brief, "other": []}


def gateway(settings, model: ScriptedModel):
    return build_gateway(settings, {"gemini": model})


def _docx(text: str) -> bytes:
    from docx import Document

    document = Document()
    for line in text.strip().splitlines():
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


async def read_candidate(session_factory, llm, *, resume: str = RESUME, tag: str | None = None,
                         org_id: UUID | None = None, user_id: UUID | None = None) -> dict[str, Any]:
    """Seed one candidate and read their resume through the real pipeline.
    With `org_id`/`user_id` (a user registered through the API) the candidate
    is put in that workspace, so the API can be called as that recruiter."""
    from recruiter_ai.twin.runtime import process_candidate_job

    tag = tag or uuid4().hex[:8]
    async with session_factory() as s:
        if org_id is None:
            org = Organization(id=uuid4(), name=f"g1-{tag}")
            user = User(id=uuid4(), email=f"g1-{tag}@example.com", password_hash="!", name="Rina Recruiter")
            s.add_all([org, user])
            await s.flush()
            s.add(Membership(organization_id=org.id, user_id=user.id, role="owner"))
        else:
            org, user = await s.get(Organization, org_id), await s.get(User, user_id)
        goal = HiringGoal(id=uuid4(), organization_id=org.id, created_by=user.id, title="Backend Engineer",
                          description_raw="Backend engineer.", status="published")
        s.add(goal)
        await s.flush()
        s.add(Role(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, function_label="Software Engineering",
                   function_confidence="known"))
        reqs: dict[str, UUID] = {}
        for key, name, desc, importance, kind in REQUIREMENTS:
            r = Requirement(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, version=1, name=name, description=desc,
                            importance=importance, type=kind, source="recruiter", confirmation_state="confirmed")
            s.add(r)
            reqs[key] = r.id
        cand = Candidate(id=uuid4(), organization_id=org.id, name="Asha Testcase", email="asha.testcase@example.com", source="manual")
        s.add(cand)
        await s.flush()
        app = CandidateApplication(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, candidate_id=cand.id,
                                   stage="applied", source="manual")
        s.add(app)
        await s.flush()
        content = _docx(resume)
        sha = hashlib.sha256(content + tag.encode()).hexdigest()
        key = await store_file(sha, content, organization_id=org.id)
        art = ResumeArtifact(id=uuid4(), organization_id=org.id, candidate_id=cand.id, application_id=app.id, s3_key=key,
                             content_sha256=sha, file_name="asha.docx",
                             mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             parse_status="pending")
        s.add(art)
        await s.flush()
        job = CandidateProcessingJob(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, application_id=app.id,
                                     resume_artifact_id=art.id, status="queued", current_stage="received")
        s.add(job)
        await s.commit()
        ids = {"org": org.id, "user": user.id, "goal": goal.id, "app": app.id, "job": job.id, "cand": cand.id, "reqs": reqs}
    embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    await process_candidate_job(session_factory, llm, embeddings, ids["job"], arq_pool=None)
    return ids


async def snapshot(session_factory, ids: dict[str, Any]) -> dict[str, Any]:
    """What the Twin concluded, with ids and times removed, for exact comparison."""
    names = {v: k for k, v in ids["reqs"].items()}
    async with session_factory() as s:
        repo = TenantRepository(s, ids["org"])
        app = await s.get(CandidateApplication, ids["app"])
        decisions = (await s.execute(select(Decision).where(Decision.application_id == ids["app"])
                                     .order_by(Decision.created_at))).scalars().all()
        judgments = await repo.get_judgments(ids["app"])
        evidence = (await s.execute(select(CandidateEvidence).where(CandidateEvidence.application_id == ids["app"])
                                    .order_by(CandidateEvidence.created_at, CandidateEvidence.verbatim_text))).scalars().all()
        events = (await s.execute(select(TimelineEvent).where(TimelineEvent.application_id == ids["app"])
                                  .order_by(TimelineEvent.sort_key, TimelineEvent.title))).scalars().all()
        ev_key = {e.id: f"{e.source_type}:{e.verbatim_text}" for e in evidence}
        return {
            "stage": app.stage,
            "eligibility": app.eligibility_status,
            "current_lane": app.current_lane,
            "decisions": [{"lane": d.lane, "type": d.decision_type, "eligibility": d.eligibility_status, "reason": d.reason,
                           "requirement_states": {names.get(UUID(k), k): v for k, v in d.requirement_states.items()},
                           "evidence": sorted(ev_key.get(e, "?") for e in d.evidence_ids), "next_action": d.next_action,
                           "function_match": (d.function_state or {}).get("function_match"),
                           "created_by": d.created_by} for d in decisions],
            "judgments": {names[j.requirement_id]: {"state": j.state, "reason": j.reason, "unknowns": j.unknowns,
                                                    "contradictions": j.contradictions,
                                                    "evidence": sorted(ev_key.get(e, "?") for e in j.evidence_ids)}
                          for j in judgments if j.requirement_id in names},
            "evidence": sorted(({"requirement": names.get(e.requirement_id), "type": e.evidence_type, "source": e.source_type,
                                 "text": e.verbatim_text, "state": e.state, "verified": e.verified,
                                 "locator": {k: v for k, v in (e.source_locator or {}).items() if k in ("start", "end", "match")}}
                                for e in evidence), key=lambda r: json.dumps(r, sort_keys=True)),
            "timeline": [{"title": t.title, "why": t.why, "actor": t.actor} for t in events],
        }
