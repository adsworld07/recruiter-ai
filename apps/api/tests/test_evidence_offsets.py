"""J3 (G-11, G-27): deterministic segmentation; evidence verified against the
original extracted text with reproducible offsets; unverified evidence is kept
for audit but never cited; extracted emails must appear in the resume."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

from recruiter_ai.intelligence.segmentation import locate_span, segment_resume, span_reproduces

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_segments_are_exact_slices_for_many_inputs() -> None:
    rng = random.Random(1234)
    vocab = ["Experience", "Skills:", "EDUCATION", "Python", "Led a team", "\t", "  ", "", "Built APIs.", "x" * 200]
    for _ in range(300):
        text = "\n".join(rng.choice(vocab) for _ in range(rng.randint(0, 40)))
        for seg in segment_resume(text):
            assert text[seg.start:seg.end] == seg.text
            assert seg.text == seg.text.strip() and seg.text


def test_section_headers_label_following_blocks() -> None:
    text = "Asha Synthetic\n\nWork Experience\nEngineer, Contoso\nBuilt APIs\n\nSkills:\nPython, SQL\n"
    assert [(s.section, s.text) for s in segment_resume(text)] == [
        ("Header", "Asha Synthetic"),
        ("Experience", "Engineer, Contoso\nBuilt APIs"),
        ("Skills", "Python, SQL"),
    ]


def test_locate_span_is_exact_or_whitespace_tolerant_only() -> None:
    original = "Built  and operated\nPython services.\nDesigned PostgreSQL schemas."
    exact = locate_span(original, "Designed PostgreSQL schemas.")
    assert exact.match == "exact" and original[exact.start:exact.end] == "Designed PostgreSQL schemas."
    ws = locate_span(original, "Built and operated Python services.")
    assert ws.match == "whitespace"
    assert span_reproduces(original, "Built and operated Python services.", ws.start, ws.end)
    assert locate_span(original, "designed postgresql schemas.") is None  # case-sensitive
    assert locate_span(original, "Designed Postgres schemas.") is None  # paraphrase
    assert locate_span(original, "") is None


async def test_pipeline_verifies_against_original_text(settings, session_factory, tmp_path, monkeypatch) -> None:
    from sqlalchemy import select

    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, ResumeArtifact
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"]
    exact_quote = "Designed PostgreSQL schemas and tuned slow queries, cutting p95 latency by 40%."
    paraphrase = "Expert PostgreSQL database architect"  # not in the resume
    prompts: list[str] = []

    class Extractor(FakeProvider):
        async def complete_json(self, *, schema_name, system="", messages=(), **kwargs):
            prompts.append(json.dumps(messages, default=str))
            outputs = {
                "ExtractResult": {
                    "spans": [
                        {"requirement_key": "R2", "verbatim_text": exact_quote, "proposed_state": "supported"},
                        {"requirement_key": "R2", "verbatim_text": paraphrase, "proposed_state": "supported"},
                        {"requirement_key": "R1", "verbatim_text": "Built and operated Python (FastAPI) backend\n services", "proposed_state": "supported"},
                    ],
                    "candidate_email": "invented.address@example.com",
                    "candidate_function_source_spans": ["Senior Software Engineer"],
                },
                "JudgeResult": {
                    "judgments": [
                        {"requirement_key": "R1", "state": "supported", "reason": "a"},
                        {"requirement_key": "R2", "state": "supported", "reason": "b"},
                        {"requirement_key": "R3", "state": "unknown", "reason": "c"},
                    ],
                    "function_match": "known_match",
                    "function_reason": "x",
                },
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
                "PlanInvestigationResult": {"investigate": False, "reason": "x"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }
            return json.dumps(outputs.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Extractor("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]

    async with session_factory() as session:
        app = (await session.execute(
            select(CandidateApplication).order_by(CandidateApplication.created_at.desc())
        )).scalars().first()
        artifact = (await session.execute(select(ResumeArtifact).where(ResumeArtifact.application_id == app.id))).scalar_one()
        evidence = (await session.execute(
            select(CandidateEvidence).where(CandidateEvidence.application_id == app.id, CandidateEvidence.evidence_type == "requirement")
        )).scalars().all()
        decision = await session.get(Decision, app.current_decision_id)
        candidate = await session.get(Candidate, app.candidate_id)

    original = artifact.extracted_text
    by_text = {e.verbatim_text: e for e in evidence}
    # Verified spans reproduce from their offsets in the ORIGINAL text.
    for e in evidence:
        if e.verified:
            loc = e.source_locator
            assert span_reproduces(original, e.verbatim_text, loc["start"], loc["end"]), e.verbatim_text
    assert by_text[exact_quote].verified and by_text[exact_quote].source_locator["match"] == "exact"
    assert by_text["Built and operated Python (FastAPI) backend\n services"].verified  # whitespace-tolerant
    # The paraphrase is kept for audit, explicitly unverified, and never cited.
    assert by_text[paraphrase].verified is False and by_text[paraphrase].source_locator == {"unverified": True}
    assert by_text[paraphrase].id not in (decision.evidence_ids or [])
    assert all(eid in {e.id for e in evidence if e.verified} or eid not in {e.id for e in evidence} for eid in decision.evidence_ids)
    assert decision.decision_policy_version == "v14-years-in-other-words"
    # The extractor saw the whole resume, not retrieved chunks.
    assert any("Contoso Data" in p for p in prompts)
    # An email not present in the resume is not stored.
    assert candidate.email is None
