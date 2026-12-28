import hashlib
import io
from uuid import uuid4

import docx
import pytest
from httpx import AsyncClient

from tests.test_tenancy import register_user
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.infra.storage import store_file


async def _create_test_candidate(client: AsyncClient, session_factory, name: str, email: str) -> tuple[str, str]:
    """Helper to create published goal, candidate, and application."""
    goal_res = await client.post(
        "/v1/hiring-goals",
        json={"title": f"Goal for {name}", "description_raw": "Job description"},
    )
    assert goal_res.status_code == 201
    goal_id = goal_res.json()["id"]

    async with session_factory() as session:
        from recruiter_ai.domain.models.hiring import HiringGoal
        goal_record = await session.get(HiringGoal, goal_id)
        goal_record.status = "published"
        await session.commit()

    cand_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": name, "email": email},
    )
    assert cand_res.status_code == 201
    app_id = cand_res.json()["application_id"]
    cand_id = cand_res.json()["candidate_id"]
    return app_id, cand_id


@pytest.mark.asyncio
async def test_candidate_resume_pdf_flow(client: AsyncClient, session_factory):
    """Verify PDF resume metadata and streaming endpoint."""
    user = await register_user(client, email="recruiter_pdf@example.com", organization_name="PDF Corp")
    org_id = user["organization_id"]

    app_id, cand_id = await _create_test_candidate(client, session_factory, "Alice Walker", "alice@example.com")

    pdf_bytes = b"%PDF-1.5 test resume binary content for pdf candidate"
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    s3_key = await store_file(sha, pdf_bytes)

    async with session_factory() as session:
        artifact = ResumeArtifact(
            id=uuid4(),
            organization_id=org_id,
            candidate_id=cand_id,
            application_id=app_id,
            s3_key=s3_key,
            content_sha256=sha,
            file_name="Alice_Walker_Original_Resume.pdf",
            mime_type="application/pdf",
            parse_status="success",
        )
        session.add(artifact)
        await session.commit()

    # 1. Fetch metadata
    meta_res = await client.get(f"/v1/applications/{app_id}/resume")
    assert meta_res.status_code == 200
    meta = meta_res.json()
    assert meta["has_resume"] is True
    assert meta["preview_type"] == "pdf"
    assert meta["filename"] == "Alice_Walker_Original_Resume.pdf"
    assert meta["mime_type"] == "application/pdf"
    assert meta["file_size"] == len(pdf_bytes)
    assert meta["content_sha256"] == sha

    # 2. Stream inline
    file_res = await client.get(f"/v1/applications/{app_id}/resume/file")
    assert file_res.status_code == 200
    assert file_res.content == pdf_bytes
    assert "inline" in file_res.headers["content-disposition"]
    assert "Alice_Walker_Original_Resume.pdf" in file_res.headers["content-disposition"]
    assert file_res.headers["content-type"] == "application/pdf"

    # 3. Stream download
    dl_res = await client.get(f"/v1/applications/{app_id}/resume/file?download=true")
    assert dl_res.status_code == 200
    assert dl_res.content == pdf_bytes
    assert "attachment" in dl_res.headers["content-disposition"]


@pytest.mark.asyncio
async def test_candidate_resume_docx_preview(client: AsyncClient, session_factory):
    """Verify DOCX document conversion into formatted preview HTML."""
    user = await register_user(client, email="recruiter_docx@example.com", organization_name="DOCX Corp")
    org_id = user["organization_id"]

    app_id, cand_id = await _create_test_candidate(client, session_factory, "Jane Developer", "jane@example.com")

    # Generate a real DOCX in memory
    doc = docx.Document()
    doc.add_heading("Jane Developer", 0)
    doc.add_heading("Technical Experience", 1)
    p = doc.add_paragraph("Principal Systems Architect")
    p.runs[0].bold = True
    doc.add_paragraph("Architected high throughput streaming engine", style="List Bullet")
    doc.add_paragraph("Reduced query latency by 45%", style="List Bullet")

    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Core Competency"
    table.cell(0, 1).text = "Proficiency"
    table.cell(1, 0).text = "Distributed Systems"
    table.cell(1, 1).text = "Expert"

    buf = io.BytesIO()
    doc.save(buf)
    docx_bytes = buf.getvalue()
    sha = hashlib.sha256(docx_bytes).hexdigest()
    s3_key = await store_file(sha, docx_bytes)

    async with session_factory() as session:
        artifact = ResumeArtifact(
            id=uuid4(),
            organization_id=org_id,
            candidate_id=cand_id,
            application_id=app_id,
            s3_key=s3_key,
            content_sha256=sha,
            file_name="Jane_Dev_Resume.docx",
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            parse_status="success",
        )
        session.add(artifact)
        await session.commit()

    meta_res = await client.get(f"/v1/applications/{app_id}/resume")
    assert meta_res.status_code == 200
    meta = meta_res.json()
    assert meta["has_resume"] is True
    assert meta["preview_type"] == "docx"
    assert meta["filename"] == "Jane_Dev_Resume.docx"
    assert meta["docx_html"] is not None

    # Verify structured elements in HTML
    html = meta["docx_html"]
    assert "Jane Developer" in html
    assert "docx-title" in html
    assert "Technical Experience" in html
    assert "docx-h1" in html
    assert "<strong>Principal Systems Architect</strong>" in html
    assert "Architected high throughput streaming engine" in html
    assert "<li" in html
    assert "<table" in html
    assert "Distributed Systems" in html

    # Verify download of original docx file
    dl_res = await client.get(f"/v1/applications/{app_id}/resume/file?download=true")
    assert dl_res.status_code == 200
    assert dl_res.content == docx_bytes


@pytest.mark.asyncio
async def test_candidate_resume_legacy_doc_fallback(client: AsyncClient, session_factory):
    """Verify legacy Word (.doc) receives clear fallback state while download works."""
    user = await register_user(client, email="recruiter_legacy@example.com", organization_name="Legacy Corp")
    org_id = user["organization_id"]

    app_id, cand_id = await _create_test_candidate(client, session_factory, "Bob Vance", "bob@example.com")

    doc_bytes = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 legacy word 97 binary stream"
    sha = hashlib.sha256(doc_bytes).hexdigest()
    s3_key = await store_file(sha, doc_bytes)

    async with session_factory() as session:
        artifact = ResumeArtifact(
            id=uuid4(),
            organization_id=org_id,
            candidate_id=cand_id,
            application_id=app_id,
            s3_key=s3_key,
            content_sha256=sha,
            file_name="Bob_Resume.doc",
            mime_type="application/msword",
            parse_status="pending",
        )
        session.add(artifact)
        await session.commit()

    meta_res = await client.get(f"/v1/applications/{app_id}/resume")
    assert meta_res.status_code == 200
    meta = meta_res.json()
    assert meta["has_resume"] is True
    assert meta["preview_type"] == "unsupported"
    assert meta["filename"] == "Bob_Resume.doc"

    dl_res = await client.get(f"/v1/applications/{app_id}/resume/file?download=true")
    assert dl_res.status_code == 200
    assert dl_res.content == doc_bytes


@pytest.mark.asyncio
async def test_candidate_without_resume(client: AsyncClient, session_factory):
    """Verify clean empty state when candidate has no resume artifact."""
    await register_user(client, email="recruiter_no_resume@example.com", organization_name="Empty Corp")

    app_id, _ = await _create_test_candidate(client, session_factory, "No Resume Candidate", "none@example.com")

    meta_res = await client.get(f"/v1/applications/{app_id}/resume")
    assert meta_res.status_code == 200
    meta = meta_res.json()
    assert meta["has_resume"] is False

    file_res = await client.get(f"/v1/applications/{app_id}/resume/file")
    assert file_res.status_code == 404
