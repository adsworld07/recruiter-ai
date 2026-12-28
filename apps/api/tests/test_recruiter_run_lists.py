"""Recruiter run (23 Dec 2026): spreadsheets as people really keep them, and one city by either name."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from tests.test_candidate_journey import seed
from tests.test_csv_import import _goal
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.sourcing import csv_import

TITLED = ("Leeds sellers - spring list,,,,\n"
          ",,,,\n"
          "Name,Email,Tel,Exp CTC,Remarks\n"
          "Nadia Testcase,nadia@example.com,07700 900555,22,keen and quick\n"
          ",,,,\n"
          "Omar Testcase,omar[at]example,07700 900556,,\n")


def test_a_title_above_the_headings_is_not_the_headings() -> None:
    parsed = csv_import.parse(TITLED.encode())
    assert parsed.headers == ["Name", "Email", "Tel", "Exp CTC", "Remarks"]
    assert [r["Name"] for r in parsed.rows] == ["Nadia Testcase", "Omar Testcase"]
    assert parsed.numbers == [4, 6]  # as the spreadsheet numbers them


def test_short_column_names_are_understood() -> None:
    got = csv_import.suggest_mapping(["Name", "Tel", "Exp CTC", "Curr. CTC", "Remarks"])
    assert got == {"name": "Name", "phone": "Tel", "expected_ctc": "Exp CTC", "current_ctc": "Curr. CTC"}


@pytest.mark.parametrize("text", ["Name\nAsha Testcase\nBo Testcase\n", "People,\nAsha Testcase,asha@example.com\n"])
def test_a_plain_list_keeps_its_first_row_as_the_heading(text) -> None:
    assert csv_import.parse(text.encode()).headers[0] in ("Name", "People")


async def _import(client, goal, text, mapping):
    res = await client.post(f"/v1/hiring-goals/{goal}/candidates/csv/import", files={"file": ("c.csv", text, "text/csv")}, data={"mapping": json.dumps(mapping)})
    assert res.status_code == 201, res.text
    return res.json()


ALL = {"name": "Name", "email": "Email", "phone": "Tel", "expected_ctc": "Exp CTC"}


async def test_a_mistyped_email_costs_the_email_not_the_person(app, client, session_factory) -> None:
    goal = await _goal(client, session_factory, "rrl1")
    app.state.arq_pool = AsyncMock()
    out = await _import(client, goal, TITLED, ALL)
    assert out["imported"] == 2 and out["errors"] == []
    assert out["notes"] == [{"row": 6, "reason": "Omar Testcase was added without an email: “omar[at]example” isn't an email address. "
                                                "You can correct it on their page."}]
    people = {r["candidate"]["name"]: r["candidate"] for r in (await client.get(f"/v1/hiring-goals/{goal}/applications")).json()}
    assert people["Omar Testcase"]["email"] is None
    # A bare figure stays as written; nobody guesses what it counts.
    assert people["Nadia Testcase"]["pay"]["expected_ctc"]["text"] == "22 (unit not given)"


async def test_someone_already_here_is_said_to_have_changed_when_they_did(app, client, session_factory) -> None:
    goal = await _goal(client, session_factory, "rrl2")
    app.state.arq_pool = AsyncMock()
    plain = "Name,Email\nNadia Testcase,nadia@example.com\nBo Testcase,bo@example.com\n"
    await _import(client, goal, plain, {"name": "Name", "email": "Email"})
    more = "Name,Email,Exp CTC\nNadia Testcase,nadia@example.com,22 LPA\nBo Testcase,bo@example.com,\n"
    out = await _import(client, goal, more, {"name": "Name", "email": "Email", "expected_ctc": "Exp CTC"})
    assert out["already_on_role"] == 2
    assert out["notes"] == [{"row": 2, "reason": "Nadia Testcase was already on this role. I added what your file says: expected pay 22 LPA."}]
    again = await _import(client, goal, more, {"name": "Name", "email": "Email", "expected_ctc": "Exp CTC"})
    assert again["notes"] == []


# ------------------------------------------------------------------ people search


async def test_a_city_is_found_by_either_of_its_names(client, session_factory) -> None:
    s = await seed(client, session_factory, "rrl3")
    async with session_factory() as ss:
        a = await ss.get(CandidateApplication, UUID(s["app_id"]))
        ss.add(ResumeArtifact(id=uuid4(), organization_id=a.organization_id, candidate_id=a.candidate_id, application_id=a.id, s3_key="k",
                              content_sha256="3" * 64, file_name="r.pdf", mime_type="application/pdf", parse_status="success",
                              extracted_text="ASHA TESTCASE\nWhitefield, Bengaluru\nJava services for payments\n"))
        await ss.commit()
    for q, whole in (("java payments bangalore", True), ("java payments Bengaluru", True), ("bangalore", True), ("java payments mumbai", False)):
        got = (await client.get("/v1/people", params={"q": q})).json()
        assert got["total"] == 1 and got["partial"] is not whole, q
    assert "Bengaluru" in (await client.get("/v1/people", params={"q": "bangalore"})).json()["people"][0]["quote"]


def test_uk_pay_headings_are_recognised():
    from recruiter_ai.sourcing.csv_import import suggest_mapping

    assert suggest_mapping(["Full Name", "Current Base", "Exp Base"]) == {
        "name": "Full Name", "current_ctc": "Current Base", "expected_ctc": "Exp Base"}
    assert suggest_mapping(["Name", "Base Salary", "Expected Base Salary"]) == {
        "name": "Name", "current_ctc": "Base Salary", "expected_ctc": "Expected Base Salary"}


async def test_the_download_can_ask_for_the_phone_number_on_the_resume(client, session_factory) -> None:
    """Their page shows it; the spreadsheet left it empty for everyone added by resume."""
    s = await seed(client, session_factory, "rrl4")
    async with session_factory() as ss:
        a = await ss.get(CandidateApplication, UUID(s["app_id"]))
        ss.add(ResumeArtifact(id=uuid4(), organization_id=a.organization_id, candidate_id=a.candidate_id, application_id=a.id, s3_key="k4",
                              content_sha256="4" * 64, file_name="r.pdf", mime_type="application/pdf", parse_status="success",
                              extracted_text="ASHA TESTCASE\n07700 900201 | Leeds\nJava 2019 - 2023\n"))
        await ss.commit()
    url = f"/v1/hiring-goals/{s['goal_id']}/applications"
    [asked] = (await client.get(url, params={"phones": "true"})).json()
    assert asked["candidate"]["phone"] == "07700 900201"
    assert asked["candidate"]["phone"] == (await client.get(f"/v1/applications/{s['app_id']}")).json()["phone"]
