"""S4 (D21): CSV candidate import. Preview writes nothing; each row stands alone;
people are deduplicated by email like every other door, read from what the
row says (S2), and never contacted."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock
from uuid import UUID

from sqlalchemy import func, select

from tests.conftest import register_user
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.investigation import InvestigationCommunication
from recruiter_ai.sourcing import csv_import

CSV = (
    "Full Name,E-mail,Designation,Company,Key Skills,Notes for us\n"
    "Asha Synthetic,ASHA@example.com,Senior Backend Engineer,Northwind,\"Python, PostgreSQL\",keen\n"
    "No Email Person,,Data Engineer,Contoso,Spark,\n"
    ",not-an-email,QA,,,\n"
    "Asha Again,asha@example.com,Engineer,,,\n"
    ",,,,,\n"
)


async def _goal(client, session_factory, org: str, *, status: str = "published") -> str:
    await register_user(client, email=f"r@{org}.example.com", organization_name=org)
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    async with session_factory() as session:
        (await session.get(HiringGoal, UUID(goal_id))).status = status
        await session.commit()
    return goal_id


def test_mapping_is_suggested_from_header_names() -> None:
    parsed = csv_import.parse(CSV.encode())
    assert parsed.headers[:2] == ["Full Name", "E-mail"]
    assert csv_import.suggest_mapping(parsed.headers) == {
        "name": "Full Name", "email": "E-mail", "current_title": "Designation",
        "current_company": "Company", "skills": "Key Skills",
    }
    assert len(parsed.rows) == 4  # the empty row is dropped


def test_semicolon_and_excel_utf8_bom_files_parse() -> None:
    data = "﻿Name;Email\nMeera Synthetic;meera@example.com\n".encode("utf-8")
    parsed = csv_import.parse(data)
    assert parsed.headers == ["Name", "Email"] and parsed.rows[0]["Email"] == "meera@example.com"


async def test_preview_writes_nothing(client, session_factory) -> None:
    goal_id = await _goal(client, session_factory, "csvpreview")
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates/csv/preview", files={"file": ("c.csv", CSV, "text/csv")})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["row_count"] == 4 and body["suggested_mapping"]["email"] == "E-mail"
    assert {"key": "skills", "label": "Skills"} in body["fields"]
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(Candidate))).scalar() == 0


async def test_import_reports_each_row_and_reads_good_ones(app, client, session_factory) -> None:
    goal_id = await _goal(client, session_factory, "csvimport")
    app.state.arq_pool = AsyncMock()
    mapping = {"name": "Full Name", "email": "E-mail", "current_title": "Designation",
               "current_company": "Company", "skills": "Key Skills"}
    res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates/csv/import",
        files={"file": ("c.csv", CSV, "text/csv")}, data={"mapping": json.dumps(mapping)},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["imported"] == 2 and body["reading"] == 2 and body["already_on_role"] == 0
    assert body["errors"] == [
        {"row": 4, "reason": "'not-an-email' is not a valid email address."},
        {"row": 5, "reason": "Same email as row 2."},
    ]
    async with session_factory() as session:
        apps = (await session.execute(select(CandidateApplication))).scalars().all()
        assert {a.source for a in apps} == {"csv_import"}
        artifacts = (await session.execute(select(ResumeArtifact))).scalars().all()
        asha = next(a for a in artifacts if "Asha Synthetic" in a.extracted_text)
        assert "Experience\nSenior Backend Engineer, Northwind (current)" in asha.extracted_text
        assert "keen" not in asha.extracted_text  # unmapped columns are never read
        assert (await session.execute(select(func.count()).select_from(CandidateProcessingJob))).scalar() == 2
        assert (await session.execute(select(func.count()).select_from(InvestigationCommunication))).scalar() == 0
    assert app.state.arq_pool.enqueue_job.await_count == 2

    # Importing the same file again: nobody is added twice, with or without an email.
    again = (await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates/csv/import",
        files={"file": ("c.csv", CSV, "text/csv")}, data={"mapping": json.dumps(mapping)},
    )).json()
    assert again["imported"] == 0 and again["already_on_role"] == 2


async def test_bad_mapping_and_closed_roles_are_refused(client, session_factory) -> None:
    goal_id = await _goal(client, session_factory, "csvbad")
    url = f"/v1/hiring-goals/{goal_id}/candidates/csv/import"
    res = await client.post(url, files={"file": ("c.csv", CSV, "text/csv")}, data={"mapping": json.dumps({"skills": "Key Skills"})})
    assert res.status_code == 422 and "name or an email" in res.json()["error"]["message"]
    res = await client.post(url, files={"file": ("c.csv", CSV, "text/csv")}, data={"mapping": json.dumps({"name": "Nope"})})
    assert res.status_code == 422 and "not in the file" in res.json()["error"]["message"]
    res = await client.post(url, files={"file": ("c.csv", b"\x00\xff\xfe binary", "text/csv")}, data={"mapping": "{}"})
    assert res.status_code == 422

    closed = await _goal(client, session_factory, "csvclosed", status="closed")
    res = await client.post(f"/v1/hiring-goals/{closed}/candidates/csv/preview", files={"file": ("c.csv", CSV, "text/csv")})
    assert res.status_code == 409 and "closed" in res.json()["error"]["message"]


async def test_csv_import_is_tenant_scoped(client, session_factory) -> None:
    goal_id = await _goal(client, session_factory, "csvowner")
    await client.post("/v1/auth/logout")
    await register_user(client, email="x@csvintruder.example.com", organization_name="Intruder")
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates/csv/preview", files={"file": ("c.csv", CSV, "text/csv")})
    assert res.status_code == 404


async def test_a_name_only_row_asks_for_a_resume_instead_of_looking_stuck(app, client, session_factory) -> None:
    """Found in the browser drive: a row with only a name and email had nothing
    to read, got no job, and showed as "processing" forever."""
    from recruiter_ai.domain.models.attention import AttentionItem

    goal_id = await _goal(client, session_factory, "csvnameonly")
    app.state.arq_pool = AsyncMock()
    res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates/csv/import",
        files={"file": ("c.csv", "Name,Email\nOnly Name,only.name@example.com\n", "text/csv")},
        data={"mapping": json.dumps({"name": "Name", "email": "Email"})},
    )
    assert res.json()["imported"] == 1 and res.json()["reading"] == 0
    item = (await client.get(f"/v1/hiring-goals/{goal_id}/applications")).json()[0]
    assert item["attention_kind"] == "nothing_to_read" and item["processing_status"] is None

    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    up = await client.post(f"/v1/applications/{item['application_id']}/resume", files={"file": ("cv.pdf", pdf, "application/pdf")})
    assert up.status_code == 200, up.text
    async with session_factory() as session:
        still_open = (await session.execute(
            select(AttentionItem).where(AttentionItem.status == "open", AttentionItem.reason == "nothing_to_read")
        )).scalars().all()
    assert still_open == []
    item = (await client.get(f"/v1/hiring-goals/{goal_id}/applications")).json()[0]
    assert item["processing_status"] == "queued"
