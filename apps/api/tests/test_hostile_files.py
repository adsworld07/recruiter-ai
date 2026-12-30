"""F2 (CTO review 2026-12-23): one bad file used to stop the worker. It was
opened inside the worker itself with no limit on time, memory or size."""

from __future__ import annotations

import asyncio
import io
import sys
import time

import pytest
from sqlalchemy import select

from tests import hostile_files as bad
from tests.safety_support import DOCX, ScriptedModel, docx_bytes, gateways, make_reading
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import Decision, ResumeArtifact
from recruiter_ai.domain.next_step import load_standings
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.runtime import process_candidate_job

PDF = "application/pdf"


@pytest.fixture(autouse=True)
def _uploads(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))


async def _held(session_factory, r) -> str:
    """The candidate is on hold for the recruiter, with a reason in plain words."""
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, r.job_id)
        app = await session.get(CandidateApplication, r.application_id)
        artifact = await session.get(ResumeArtifact, r.artifact_id)
        items = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == r.application_id))).scalars().all()
        decisions = (await session.execute(select(Decision).where(Decision.application_id == r.application_id))).scalars().all()
    assert (job.status, job.last_error_code) == ("completed", "UNREADABLE_RESUME"), (job.status, job.last_error_code, job.last_error_detail)
    assert artifact.parse_status == "unreadable" and app.waiting_for == "recruiter"
    assert [i.reason for i in items] == ["unreadable_resume"] and decisions == []
    said = items[0].context["description"]
    for word in ("Traceback", "Error", "zlib", "MemoryError", "SIG", "None"):
        assert word not in said
    assert "won't contact" in said
    return said


@pytest.mark.parametrize(("make", "mime", "says"), [
    (bad.docx_bomb, DOCX, "far larger"),
    (bad.docx_xml_bomb, DOCX, "far larger"),
    (bad.many_pages, PDF, "more than 50 pages"),
    (bad.locked_pdf, PDF, "password"),
    (bad.damaged_pdf, PDF, "damaged"),
])
async def test_a_bad_file_is_held_with_a_plain_reason(settings, session_factory, make, mime, says) -> None:
    model = ScriptedModel()
    r = await make_reading(session_factory, content=make(), mime=mime)
    llm, emb = gateways(settings, model)
    began = time.monotonic()
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    assert says in await _held(session_factory, r)
    assert model.calls == []  # nothing about it reached the AI
    # The reason is in the one line every screen shows, not only in the activity list.
    async with session_factory() as session:
        app = await session.get(CandidateApplication, r.application_id)
        step = (await load_standings(TenantRepository(session, app.organization_id), [app]))[app.id].step
    assert (step.who, step.kind) == ("you", "unreadable_resume") and says in step.label
    assert time.monotonic() - began < 20


async def test_a_slow_file_is_stopped_and_the_worker_keeps_running(settings, session_factory, monkeypatch) -> None:
    from recruiter_ai.intelligence import file_reader

    monkeypatch.setattr(file_reader, "WALL_SECONDS", 3)
    # Linux enforces the memory limit, which this file would reach before the
    # clock. The memory limit has its own test below; this one is about time.
    monkeypatch.setattr(file_reader, "MEMORY_BYTES", 4 * 1024**3)
    slow = await make_reading(session_factory, content=bad.slow_pdf(250_000), mime=PDF)
    good = await make_reading(session_factory, content=bad.good_pdf(), mime=PDF)
    llm, emb = gateways(settings, ScriptedModel())
    gaps: list[float] = []

    async def ticking() -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.05)
            gaps.append(time.monotonic() - last)
            last = time.monotonic()

    ticker = asyncio.create_task(ticking())
    began = time.monotonic()
    await asyncio.gather(process_candidate_job(session_factory, llm, emb, slow.job_id),
                         process_candidate_job(session_factory, llm, emb, good.job_id))
    ticker.cancel()
    assert "too long" in await _held(session_factory, slow)
    assert time.monotonic() - began < 15
    assert max(gaps) < 1.0, f"the worker stood still for {max(gaps):.1f}s"  # it renews leases and reads others meanwhile
    async with session_factory() as session:
        assert (await session.execute(select(Decision).where(Decision.application_id == good.application_id))).first() is not None


@pytest.mark.skipif(sys.platform != "linux", reason="macOS does not enforce a process memory limit; run in the API image")
async def test_a_file_that_needs_too_much_memory_is_held(settings, session_factory) -> None:
    r = await make_reading(session_factory, content=bad.pdf_bomb(), mime=PDF)
    llm, emb = gateways(settings, ScriptedModel())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    assert "far larger" in await _held(session_factory, r)


async def test_ordinary_files_read_exactly_as_before() -> None:
    from recruiter_ai.intelligence.file_reader import read_resume
    from recruiter_ai.intelligence.resume import extract_docx, extract_pdf

    word = docx_bytes(["Asha Synthetic", "Built Python services at Northwind for five years."])
    got = await read_resume(word, DOCX)
    assert got.text == extract_docx(word).text and got.pages == 0
    p = bad.good_pdf()
    got, want = await read_resume(p, PDF), extract_pdf(p)
    assert (got.text, got.pages, got.pages_with_images, got.hidden_chars) == (
        want.text, want.pages, want.pages_with_images, want.hidden_chars)
    fifty = await read_resume(bad.many_pages(50), PDF)
    assert fifty.pages == 50


def _set_aside(conn) -> None:
    import gc

    conn.send(gc.get_freeze_count())


def test_a_process_that_opens_a_file_does_not_sweep_what_it_inherited() -> None:
    """Python's memory sweep went through every loaded module again for each file:
    a third of the work of reading a PDF, and 29% off the speed of a PDF upload."""
    from recruiter_ai.intelligence import file_reader

    ours, theirs = file_reader._processes().Pipe(duplex=False)
    child = file_reader._processes().Process(target=_set_aside, args=(theirs,), daemon=True)
    child.start()
    assert ours.poll(30) and ours.recv() > 10_000
    child.join()


async def test_a_file_with_a_hundred_thousand_parts_is_refused_at_upload() -> None:
    """Listing the parts alone took the API over 100 MB."""
    from recruiter_ai.infra.uploads import UploadRejected, validate_resume_bytes

    content = bad.many_entries()
    began = time.monotonic()
    with pytest.raises(UploadRejected):
        validate_resume_bytes(content, "cv.docx", max_bytes=len(content))
    assert time.monotonic() - began < 0.3


async def test_a_word_preview_and_a_spreadsheet_are_opened_outside_the_api_too(monkeypatch) -> None:
    from recruiter_ai.intelligence import file_reader

    with pytest.raises(file_reader.FileHeld) as held:
        await file_reader.docx_to_html(bad.docx_bomb())
    assert "far larger" in held.value.reason
    html = await file_reader.docx_to_html(docx_bytes(["Asha Synthetic"]))
    assert "Asha Synthetic" in html

    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   b"<sheetData>" + b"<row/>" * 5_000_000 + b"</sheetData></worksheet>")
    monkeypatch.setattr(file_reader, "WALL_SECONDS", 1)
    with pytest.raises(file_reader.FileHeld):
        await file_reader.read_spreadsheet(buf.getvalue(), "people.xlsx")
