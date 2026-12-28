"""G-13: upload size/type validation on every upload path, rate limits on
abuse-prone public endpoints, and bot protection on public apply."""

from __future__ import annotations

import io
import json
import zipfile
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import func, select

from recruiter_ai.domain.models.candidate import Candidate
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.infra import ratelimit
from recruiter_ai.infra.uploads import (
    DOCX_MIME,
    MAX_RESUME_BYTES,
    PDF_MIME,
    UploadRejected,
    validate_resume_bytes,
)

from tests.conftest import add_must_have, register_user

PDF = b"%PDF-1.4\n% synthetic test document\n"


def _docx(with_document: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        if with_document:
            zf.writestr("word/document.xml", "<w:document>synthetic</w:document>")
    return buf.getvalue()


# ------------------------------------------------------------------ validator


def test_valid_pdf_and_docx_are_accepted() -> None:
    assert validate_resume_bytes(PDF, "cv.pdf").mime_type == PDF_MIME
    assert validate_resume_bytes(_docx(), "cv.DOCX").mime_type == DOCX_MIME


@pytest.mark.parametrize(
    ("content", "name", "code"),
    [
        (b"", "cv.pdf", "empty_file"),
        (b"%PDF-" + b"0" * MAX_RESUME_BYTES, "cv.pdf", "file_too_large"),
        (PDF, "cv.txt", "invalid_file_type"),
        (b"just text pretending", "cv.pdf", "invalid_file_content"),
        (PDF, "cv.docx", "invalid_file_content"),
        (_docx(), "cv.pdf", "invalid_file_content"),
        (b"PK\x03\x04not a zip", "cv.docx", "invalid_file_content"),
        (_docx(with_document=False), "cv.docx", "invalid_file_content"),
    ],
)
def test_invalid_uploads_are_rejected(content, name, code) -> None:
    with pytest.raises(UploadRejected) as exc:
        validate_resume_bytes(content, name)
    assert exc.value.code == code


# ------------------------------------------------------------------ routes


async def _goal_and_application(client, session_factory, org: str) -> tuple[UUID, UUID]:
    await register_user(client, email=f"r@{org}.example.com", organization_name=org)
    goal_id = UUID((await client.post("/v1/hiring-goals", json={"title": "Role", "description_raw": "R."})).json()["id"])
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json={"name": "Synthetic", "email": "s@example.com"})
    return goal_id, UUID(res.json()["application_id"])


async def test_single_upload_rejects_oversized_and_disguised_files(client, session_factory) -> None:
    _, app_id = await _goal_and_application(client, session_factory, "singleupload")
    big = await client.post(
        f"/v1/applications/{app_id}/resume",
        files={"file": ("cv.pdf", b"%PDF-" + b"0" * MAX_RESUME_BYTES, "application/pdf")},
    )
    assert big.status_code == 413
    fake = await client.post(f"/v1/applications/{app_id}/resume", files={"file": ("cv.pdf", b"hello", "application/pdf")})
    assert fake.status_code == 422 and fake.json()["error"]["code"] == "invalid_file_content"
    # Previously an unsupported type raised a bare ValueError (500).
    txt = await client.post(f"/v1/applications/{app_id}/resume", files={"file": ("cv.txt", b"hello", "text/plain")})
    assert txt.status_code == 422


async def test_bulk_upload_reports_rejected_files(client, session_factory) -> None:
    goal_id, _ = await _goal_and_application(client, session_factory, "bulkupload")
    res = await client.post(
        f"/v1/hiring-goals/{goal_id}/bulk-resume",
        files=[
            ("files", ("good.pdf", PDF + b"a", "application/pdf")),
            ("files", ("good.docx", _docx(), DOCX_MIME)),
            ("files", ("fake.pdf", b"nope", "application/pdf")),
            ("files", ("notes.txt", b"nope", "text/plain")),
        ],
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert len(body["job_ids"]) == 2
    assert sorted((r["filename"], r["code"]) for r in body["rejected"]) == [
        ("fake.pdf", "invalid_file_content"),
        ("notes.txt", "invalid_file_type"),
    ]


async def test_bulk_upload_caps_the_number_of_files(client, session_factory) -> None:
    from recruiter_ai.infra.uploads import MAX_BULK_FILES

    goal_id, _ = await _goal_and_application(client, session_factory, "bulkcap")
    files = [("files", (f"cv{i}.pdf", PDF, "application/pdf")) for i in range(MAX_BULK_FILES + 1)]
    res = await client.post(f"/v1/hiring-goals/{goal_id}/bulk-resume", files=files)
    assert res.status_code == 422


# ------------------------------------------------------------------ public apply


async def _public_job(client, session_factory) -> str:
    await register_user(client, email="r@publicapply.example.com", organization_name="Public Apply Org")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Engineer", "description_raw": "Build."})).json()["id"]
    async with session_factory() as session:
        (await session.get(HiringGoal, UUID(goal_id))).status = "job_drafted"
        await session.commit()
    assert (await client.post(f"/v1/hiring-goals/{goal_id}/public-job/confirm", json={"application_form": []})).status_code == 200
    async with session_factory() as session:
        (await session.get(HiringGoal, UUID(goal_id))).status = "evaluation_confirmed"
        await session.commit()
    await client.put(f"/v1/hiring-goals/{goal_id}/function", json={"function_label": "Software Engineering"})
    await add_must_have(client, goal_id)
    res = await client.post(f"/v1/hiring-goals/{goal_id}/publish")
    assert res.status_code == 201, res.text
    return res.json()["public_job"]["slug"]


async def _apply(client, slug: str, email: str, **extra):
    data = {"name": "Synthetic Applicant", "email": email, "answers": json.dumps({})} | extra
    return await client.post(
        f"/v1/public/jobs/{slug}/apply", data=data, files={"resume": ("cv.pdf", io.BytesIO(PDF), "application/pdf")}
    )


async def _candidate_count(session_factory) -> int:
    async with session_factory() as session:
        return (await session.execute(select(func.count()).select_from(Candidate))).scalar_one()


async def test_honeypot_submission_is_acknowledged_but_not_stored(client, session_factory) -> None:
    slug = await _public_job(client, session_factory)
    before = await _candidate_count(session_factory)
    res = await _apply(client, slug, "bot@example.com", website="http://spam.example")
    assert res.status_code == 201 and res.json() == {"message": "Application received."}
    assert await _candidate_count(session_factory) == before


@pytest.fixture
def one_window(monkeypatch):
    """Hold the limiter inside one fixed window.

    The limiter keys each count by `now // window`. A test that sends N+1
    requests on the wall clock fails (401 instead of 429) whenever the run
    happens to cross a window boundary, which a long full-suite run does now
    and then. Pinning the limiter's clock removes that race and nothing else.
    """
    t = 1_800_000_000.0
    monkeypatch.setattr(ratelimit, "_now", lambda: t)
    return t


async def test_public_apply_is_rate_limited_per_email(client, session_factory, one_window) -> None:
    slug = await _public_job(client, session_factory)
    statuses = [(await _apply(client, slug, "same.person@example.com")).status_code for _ in range(ratelimit.APPLY_PER_EMAIL.max_requests + 1)]
    assert statuses[-1] == 429
    assert all(s in (201, 409, 422) for s in statuses[:-1])


# ------------------------------------------------------------------ login


async def test_login_is_rate_limited_per_account(client, one_window) -> None:
    await register_user(client, email="victim@ratelimit.example.com", organization_name="RL Org")
    codes = []
    for _ in range(ratelimit.LOGIN_PER_ACCOUNT.max_requests + 1):
        res = await client.post("/v1/auth/login", json={"email": "victim@ratelimit.example.com", "password": "wrong-password"})
        codes.append(res.status_code)
    assert codes[:-1] == [401] * ratelimit.LOGIN_PER_ACCOUNT.max_requests
    assert codes[-1] == 429
    # Even the right password is refused while the window lasts.
    ok = await client.post("/v1/auth/login", json={"email": "victim@ratelimit.example.com", "password": "password123"})
    assert ok.status_code == 429


async def test_a_new_window_starts_the_count_afresh(client, monkeypatch) -> None:
    # What the flaky failure was: the same N+1 logins, split across a window
    # boundary, are never limited. This is the fixed window's documented
    # behaviour; the counting tests above pin the clock so they never race it.
    await register_user(client, email="victim@ratelimit.example.com", organization_name="RL Org")
    window = ratelimit.LOGIN_PER_ACCOUNT.window_seconds
    boundary = (1_800_000_000 // window + 1) * window
    now = {"t": float(boundary - 1)}
    monkeypatch.setattr(ratelimit, "_now", lambda: now["t"])
    codes = []
    for i in range(ratelimit.LOGIN_PER_ACCOUNT.max_requests + 1):
        if i == ratelimit.LOGIN_PER_ACCOUNT.max_requests // 2:
            now["t"] = float(boundary + 1)
        res = await client.post("/v1/auth/login", json={"email": "victim@ratelimit.example.com", "password": "wrong-password"})
        codes.append(res.status_code)
    assert codes == [401] * (ratelimit.LOGIN_PER_ACCOUNT.max_requests + 1)


# ------------------------------------------------------------------ limiter


async def test_redis_limiter_sets_expiry_once() -> None:
    redis = AsyncMock()
    redis.incr.side_effect = [1, 2]
    limiter = ratelimit.RedisRateLimiter(redis)
    assert await limiter.hit("k", 60) == 1
    assert await limiter.hit("k", 60) == 2
    redis.expire.assert_awaited_once_with("k", 60)


async def test_limiter_failure_allows_request_and_is_logged(app, client, caplog) -> None:
    broken = AsyncMock()
    broken.hit.side_effect = ConnectionError("redis down")
    app.state.rate_limiter = broken
    res = await client.post("/v1/auth/login", json={"email": "nobody@example.com", "password": "x"})
    assert res.status_code == 401  # not blocked by the limiter outage
    assert any("rate_limiter_unavailable" in r.getMessage() for r in caplog.records)


def test_client_ip_uses_forwarded_header_only_when_trusted() -> None:
    from types import SimpleNamespace

    def request(trust: bool):
        return SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(trust_forwarded_for=trust))),
            headers={"x-forwarded-for": "203.0.113.7, 10.0.0.1"},
            client=SimpleNamespace(host="10.0.0.1"),
        )

    assert ratelimit.client_ip(request(True)) == "203.0.113.7"
    assert ratelimit.client_ip(request(False)) == "10.0.0.1"
