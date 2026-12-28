"""G-21: documents without a readable text layer are never evaluated or sent
to screening; they go to the recruiter. DOCX tables are read."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from docx import Document

from recruiter_ai.intelligence.resume import extract_text_from_docx, is_unreadable

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_readability_rule() -> None:
    assert is_unreadable("")
    assert is_unreadable("   \n\t  ")
    assert is_unreadable("| | | -- 12 --")
    # A thin but real resume is readable (evaluated, not bounced).
    assert not is_unreadable("Yusuf Synthetic\nProduct Designer, Tailspin Services (2020 - present)")
    # Scan-like PDF: image pages with almost no text per page.
    assert is_unreadable("Page 1 of 2 Yusuf Synthetic Curriculum Vitae", pages=2, pages_with_images=2)
    # Image pages that also carry real text are readable.
    long_text = "Built and operated Python backend services in production for card payments. " * 3
    assert not is_unreadable(long_text, pages=1, pages_with_images=1)


def test_docx_tables_are_extracted_in_document_order() -> None:
    doc = Document()
    doc.add_paragraph("Asha Synthetic")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Northwind Payments"
    table.cell(0, 1).text = "Senior Software Engineer, 2020 - present"
    table.cell(1, 0).text = "Contoso Data"
    table.cell(1, 1).text = "Software Engineer, 2017 - 2020"
    doc.add_paragraph("Skills: Python, PostgreSQL")
    buf = io.BytesIO()
    doc.save(buf)
    text = extract_text_from_docx(buf.getvalue())
    assert text.splitlines() == [
        "Asha Synthetic",
        "Northwind Payments | Senior Software Engineer, 2020 - present",
        "Contoso Data | Software Engineer, 2017 - 2020",
        "Skills: Python, PostgreSQL",
    ]


async def test_unreadable_resume_goes_to_recruiter_without_model_calls(settings, session_factory, tmp_path, monkeypatch) -> None:
    from sqlalchemy import func, select

    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import ResumeArtifact
    from recruiter_ai.domain.models.investigation import Investigation
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from evals.twinlab.run import load_cases, run_case

    class MustNotBeCalled(FakeProvider):
        async def complete_json(self, **kwargs):
            raise AssertionError("an unreadable resume must not reach the model")

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = dict(load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"])
    case["resume"] = "\n"  # renders to a DOCX with no text
    llm = build_gateway(settings, {"gemini": MustNotBeCalled("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)

    assert record["error"] is None, record["error"]
    assert record["lane"] is None and record["decision_type"] is None  # nothing was decided
    async with session_factory() as session:
        app = (await session.execute(select(CandidateApplication).order_by(CandidateApplication.created_at.desc()))).scalars().first()
        job = (await session.execute(select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == app.id))).scalar_one()
        artifact = (await session.execute(select(ResumeArtifact).where(ResumeArtifact.application_id == app.id))).scalar_one()
        items = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == app.id))).scalars().all()
        investigations = (await session.execute(
            select(func.count()).select_from(Investigation).where(Investigation.application_id == app.id)
        )).scalar_one()
    assert artifact.parse_status == "unreadable"
    assert job.status == "completed" and job.last_error_code == "UNREADABLE_RESUME"
    assert app.waiting_for == "recruiter"
    assert [i.reason for i in items] == ["unreadable_resume"]
    assert investigations == 0  # never routed to screening
