"""D31: post once, import from anywhere, feedback from anyone.

- the job page carries schema.org/JobPosting while open, none once closed;
- an applicant's channel (`?src=`) is stored, allow-listed, and counted;
- the Indeed-format feed and the sitemap list open jobs only;
- spreadsheets: .xlsx, Naukri's HTML ".xls", old binary .xls refused, exports recognised;
- Greenhouse (Harvest v3, recorded responses): connect checks and seals, never returns
  the secret; import reads resumes and profiles, deduplicates, is admin-gated to connect;
- outside interviewers: a signed single-use link becomes ordinary feedback; cancelled,
  used and erased links stop working.
"""

from __future__ import annotations

import io
import json
import xml.etree.ElementTree as ET
import zipfile
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import register_user
from tests.test_job_feed import _publish
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.journey import InterviewFeedback, InterviewFeedbackRequest
from recruiter_ai.domain.models.sourcing import AtsConnection
from recruiter_ai.sourcing import csv_import, distribution, spreadsheet

PDF = b"%PDF-1.4 a real-looking resume\n%%EOF"


async def _published_slug(client, session_factory, goal_id: str) -> str:
    from recruiter_ai.domain.models.public_job import PublicJob

    async with session_factory() as s:
        return (await s.execute(select(PublicJob.slug).where(PublicJob.hiring_goal_id == UUID(goal_id)))).scalar_one()


async def _apply(client, slug: str, email: str, src: str | None = None):
    data = {"name": "Asha Rao", "email": email}
    if src is not None:
        data["src"] = src
    return await client.post(
        f"/v1/public/jobs/{slug}/apply", data=data, files={"resume": ("cv.pdf", io.BytesIO(PDF), "application/pdf")}
    )


# ------------------------------------------------------------ posting


async def test_job_page_carries_job_posting_data_only_while_open(client, session_factory) -> None:
    await register_user(client, email="a@post.example.com", organization_name="Post & Co")
    goal_id = await _publish(client, session_factory, "Backend Engineer")
    slug = await _published_slug(client, session_factory, goal_id)
    view = (await client.get(f"/v1/public/jobs/{slug}")).json()
    data = view["structured_data"]
    assert data["@type"] == "JobPosting" and data["title"] == "Backend Engineer"
    assert data["hiringOrganization"]["name"] == "Post & Co"
    assert data["employmentType"] == "FULL_TIME" and data["directApply"] is True
    assert data["jobLocation"]["address"] == {"@type": "PostalAddress", "addressLocality": "Bengaluru", "addressCountry": "IN"}
    assert "&lt;payment&gt;" in data["description"]  # escaped, never raw HTML from the recruiter
    assert data["validThrough"] > data["datePosted"]

    await client.post(f"/v1/hiring-goals/{goal_id}/close", json={"outcome": "stopped", "reason": "Budget cut", "acknowledge_loose_ends": True})
    assert (await client.get(f"/v1/public/jobs/{slug}")).json()["structured_data"] is None


async def test_channel_is_stored_counted_and_allow_listed(client, session_factory) -> None:
    await register_user(client, email="a@chan.example.com", organization_name="Chan")
    goal_id = await _publish(client, session_factory, "Data Engineer")
    slug = await _published_slug(client, session_factory, goal_id)
    assert (await _apply(client, slug, "one@example.com", "linkedin")).status_code == 201
    assert (await _apply(client, slug, "two@example.com", "LinkedIn")).status_code == 201
    assert (await _apply(client, slug, "three@example.com", "<script>")).status_code == 201
    assert (await _apply(client, slug, "four@example.com")).status_code == 201

    async with session_factory() as s:
        channels = sorted((await s.execute(select(CandidateApplication.channel))).scalars())
    assert channels == ["direct", "linkedin", "linkedin", "other"]

    dist = (await client.get(f"/v1/hiring-goals/{goal_id}/distribution")).json()
    assert dist["published"] is True and dist["total"] == 4
    assert dist["sources"][0] == {"key": "apply:linkedin", "label": "Applied · LinkedIn", "count": 2}
    assert dist["links"]["linkedin"].endswith(f"/jobs/{slug}?src=linkedin")
    # The composer opens with the drafted post, not empty (share-offsite takes only a URL).
    assert dist["links"]["linkedin_share"].startswith("https://www.linkedin.com/feed/?shareActive=true&text=")
    assert dist["drafts"]["linkedin_post"].startswith("We're hiring: Data Engineer")
    assert f"/jobs/{slug}?src=naukri" in dist["naukri_text"]
    assert dist["feeds"]["enabled"] is False and dist["feeds"]["can_manage"] is True


async def test_indeed_feed_and_sitemap_list_open_jobs_only(client, session_factory) -> None:
    await register_user(client, email="a@indeed.example.com", organization_name="Feedco")
    await _publish(client, session_factory, "Open Role")
    await _publish(client, session_factory, "Closed Role", close=True)
    feed = (await client.put("/v1/settings/job-feed", json={"enabled": True})).json()
    token = feed["feed_url"].rsplit("/", 1)[1].removesuffix(".xml")

    res = await client.get(f"/v1/public/job-feeds/{token}/indeed.xml")
    assert res.status_code == 200 and res.headers["content-type"].startswith("application/xml")
    root = ET.fromstring(res.content)
    jobs = root.findall("job")
    assert [j.findtext("title") for j in jobs] == ["Open Role"]
    assert jobs[0].findtext("url").endswith("?src=indeed")
    assert jobs[0].findtext("city") == "Bengaluru" and jobs[0].findtext("country") == "IN"
    assert jobs[0].findtext("jobtype") == "fulltime" and jobs[0].findtext("remotetype") == "Hybrid remote"
    assert (await client.get("/v1/public/job-feeds/not-a-real-token-at-all-xx/indeed.xml")).status_code == 404

    sitemap = (await client.get("/v1/public/jobs-sitemap")).json()
    assert len(sitemap) == 1 and sitemap[0]["slug"]

    dist_goal = (await client.get("/v1/hiring-goals")).json()
    goal_id = next(g["id"] for g in (dist_goal if isinstance(dist_goal, list) else dist_goal["items"])
                   if g["title"] == "Open Role")
    dist = (await client.get(f"/v1/hiring-goals/{goal_id}/distribution")).json()
    assert dist["feeds"]["indeed_feed_url"].endswith(f"/{token}/indeed.xml")


def test_location_parts_never_guess() -> None:
    assert distribution._location_parts("Pune") == {"addressLocality": "Pune", "addressCountry": "IN"}
    assert distribution._location_parts("Austin, Texas, USA") == {
        "addressLocality": "Austin", "addressRegion": "Texas", "addressCountry": "US",
    }
    assert distribution._location_parts("Springfield") == {"addressLocality": "Springfield"}
    assert distribution._location_parts(None) == {}
    assert distribution.normalize_channel("  Indeed ") == "indeed"
    assert distribution.normalize_channel("evil.com") == "other"


# ------------------------------------------------------------ spreadsheets


def _xlsx(rows: list[list[str]]) -> bytes:
    shared: list[str] = []
    xml_rows = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            col = chr(65 + c)
            if value.isdigit():
                cells.append(f'<c r="{col}{r}"><v>{value}</v></c>')
            else:
                shared.append(value)
                cells.append(f'<c r="{col}{r}" t="s"><v>{len(shared) - 1}</v></c>')
        xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel_ns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {ns} {rel_ns}><sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="x"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{''.join(xml_rows)}</sheetData></worksheet>")
    return buf.getvalue()


def test_xlsx_naukri_export_is_read_and_recognised() -> None:
    data = _xlsx([
        ["Name", "Email ID", "Mobile No.", "Current Designation", "Current Company", "Key Skills", "Total Experience"],
        ["Ravi Kumar", "ravi@example.com", "9876543210", "Backend Engineer", "Acme", "Python, Go", "6 Year(s)"],
    ])
    parsed = csv_import.parse(data)
    assert parsed.headers[:2] == ["Name", "Email ID"]
    assert parsed.rows[0]["Mobile No."] == "9876543210"
    assert spreadsheet.detect_source(parsed.headers) == "naukri"
    mapping = csv_import.suggest_mapping(parsed.headers)
    assert mapping == {
        "name": "Name", "email": "Email ID", "phone": "Mobile No.", "current_title": "Current Designation",
        "current_company": "Current Company", "skills": "Key Skills", "years_experience": "Total Experience",
    }
    result = csv_import.interpret(2, parsed.rows[0], mapping, source_platform="naukri")
    assert result.profile["skills"] == ["Python", "Go"] and result.profile["source_platform"] == "naukri"


def test_naukri_html_xls_linkedin_and_greenhouse_exports() -> None:
    html = (b"<html><body><table><tr><th>Name</th><th>E-mail ID</th><th>Resume Headline</th></tr>"
            b"<tr><td>Meera &amp; Co</td><td>m@example.com</td><td>Data<br>engineer</td></tr></table></body></html>")
    parsed = csv_import.parse(html)
    assert parsed.rows == [{"Name": "Meera & Co", "E-mail ID": "m@example.com", "Resume Headline": "Data\nengineer"}]
    assert spreadsheet.detect_source(parsed.headers) is None or spreadsheet.detect_source(parsed.headers) == "naukri"
    assert csv_import.suggest_mapping(parsed.headers)["summary"] == "Resume Headline"

    assert spreadsheet.detect_source(["First Name", "Last Name", "Headline", "Profile URL", "Email Address"]) == "linkedin_recruiter"
    assert spreadsheet.detect_source(["Candidate ID", "First Name", "Email", "Job", "Stage"]) == "greenhouse"
    assert spreadsheet.detect_source(["name", "email"]) is None

    with pytest.raises(ValueError, match="older Excel file"):
        csv_import.parse(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100)
    with pytest.raises(ValueError, match="damaged"):
        csv_import.parse(b"PK\x03\x04 not really a zip")


async def test_xlsx_import_through_the_route(client, session_factory) -> None:
    await register_user(client, email="a@xlsx.example.com", organization_name="Xlsx")
    goal_id = await _publish(client, session_factory, "Platform Engineer")
    data = _xlsx([["Name", "Email ID", "Key Skills"], ["Ravi Kumar", "ravi@example.com", "Python"]])
    files = {"file": ("export.xlsx", io.BytesIO(data), "application/octet-stream")}
    preview = (await client.post(f"/v1/hiring-goals/{goal_id}/candidates/csv/preview", files=files)).json()
    assert preview["row_count"] == 1 and preview["detected_source"] == "naukri"
    assert preview["detected_source_label"] == "a Naukri Resdex export"
    files = {"file": ("export.xlsx", io.BytesIO(data), "application/octet-stream")}
    res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates/csv/import", files=files,
        data={"mapping": json.dumps(preview["suggested_mapping"])},
    )
    assert res.status_code == 201, res.text
    assert res.json()["imported"] == 1 and res.json()["reading"] == 1


# ------------------------------------------------------------ Greenhouse


class FakeGreenhouse:
    """Recorded Harvest v3 behaviour: token, paginated lists, attachments."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.secret = "s3cret-value"

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}")
        if request.url.host == "auth.greenhouse.io":
            auth = request.headers.get("authorization", "")
            import base64

            user, _, pw = base64.b64decode(auth.split(" ", 1)[1]).decode().partition(":")
            if pw != self.secret:
                return httpx.Response(401, json={"error": "invalid_client"})
            return httpx.Response(200, json={"access_token": "tok", "token_type": "Bearer", "expires_in": 3600})
        if request.url.host == "files.greenhouse.example":
            # A pre-signed link: Recruiter AI's Greenhouse token must never go to another host.
            assert "authorization" not in request.headers
            return httpx.Response(200, content=PDF)
        assert request.headers["authorization"] == "Bearer tok"
        path, q = request.url.path, request.url.params
        if path == "/v3/jobs":
            return httpx.Response(200, json=[{"id": 11, "name": "Backend Engineer", "status": "open"}])
        if path == "/v3/applications":
            if q.get("cursor") == "p2":
                return httpx.Response(200, json=[{"id": 102, "candidate_id": 2, "job_id": 11, "stage_name": "Phone"},
                                                 {"id": 103, "candidate_id": 3, "job_id": 11, "stage_name": "Applied"}])
            return httpx.Response(
                200, json=[{"id": 101, "candidate_id": 1, "job_id": 11, "stage_name": "Applied"}],
                headers={"Link": '<https://harvest.greenhouse.io/v3/applications?cursor=p2>; rel="next"'},
            )
        if path == "/v3/candidates":
            return httpx.Response(200, json=[
                {"id": 1, "first_name": "Kiran", "last_name": "Shah", "company": "Acme", "title": "SRE",
                 "email_addresses": [{"value": "kiran@work.example.com", "type": "work"},
                                     {"value": "kiran@example.com", "type": "personal"}],
                 "phone_numbers": [{"value": "+91 98765 43210", "type": "mobile"}]},
                {"id": 2, "first_name": "Lata", "last_name": "Iyer", "title": "Data Engineer", "company": "Initech",
                 "email_addresses": [{"value": "lata@example.com"}]},
                {"id": 3, "first_name": "Om", "email_addresses": [{"value": "om@example.com"}]},
            ])
        if path == "/v3/attachments":
            return httpx.Response(200, json=[{"id": 9, "application_id": 101, "type": "resume", "filename": "kiran.pdf",
                                              "url": "https://files.greenhouse.example/kiran.pdf", "created_at": "2026-12-01"}])
        return httpx.Response(404)


@pytest.fixture
def fake_greenhouse(monkeypatch):
    from recruiter_ai.http.routes import greenhouse as route

    fake = FakeGreenhouse()
    monkeypatch.setattr(route, "transport_factory", lambda: httpx.MockTransport(fake.handler))
    return fake


async def test_greenhouse_connect_preview_and_import(app, client, session_factory, fake_greenhouse) -> None:
    await register_user(client, email="a@gh.example.com", organization_name="GH")
    goal_id = await _publish(client, session_factory, "Site Reliability Engineer")

    bad = await client.put("/v1/integrations/greenhouse", json={"client_id": "client-1234", "client_secret": "wrong"})
    assert bad.status_code == 422 and "did not accept" in bad.text
    ok = await client.put("/v1/integrations/greenhouse", json={"client_id": "client-1234", "client_secret": fake_greenhouse.secret})
    assert ok.status_code == 200, ok.text
    status = ok.json()
    assert status["connected"] is True and status["client_id_hint"] == "1234"
    assert fake_greenhouse.secret not in ok.text
    async with session_factory() as s:
        sealed = (await s.execute(select(AtsConnection.sealed_secret))).scalar_one()
    assert fake_greenhouse.secret not in sealed and "client-1234" not in sealed

    assert (await client.get("/v1/integrations/greenhouse/jobs")).json() == [
        {"id": 11, "name": "Backend Engineer", "opened_at": None}
    ]
    preview = (await client.get(f"/v1/hiring-goals/{goal_id}/import/greenhouse/11")).json()
    people = {p["application_id"]: p for p in preview["candidates"]}
    assert set(people) == {101, 102, 103}  # both pages read
    assert people[101]["email"] == "kiran@example.com" and people[101]["has_resume"] is True
    assert "phone" not in people[101]

    res = await client.post(f"/v1/hiring-goals/{goal_id}/import/greenhouse",
                            json={"greenhouse_job_id": 11, "application_ids": [101, 102, 103]})
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["imported"] == 3 and body["with_resume"] == 1 and body["from_profile"] == 1
    assert body["needs_resume"] == 1
    async with session_factory() as s:
        sources = set((await s.execute(select(Candidate.source))).scalars())
        artifacts = (await s.execute(select(ResumeArtifact.file_name))).scalars().all()
        jobs = (await s.execute(select(CandidateProcessingJob))).scalars().all()
    assert sources == {"greenhouse_import"}
    assert "kiran.pdf" in artifacts and any("Greenhouse" in a for a in artifacts)
    assert len(jobs) == 2

    again = (await client.post(f"/v1/hiring-goals/{goal_id}/import/greenhouse",
                               json={"greenhouse_job_id": 11, "application_ids": [101, 102, 103]})).json()
    assert again["imported"] == 0 and again["already_on_role"] == 3
    preview = (await client.get(f"/v1/hiring-goals/{goal_id}/import/greenhouse/11")).json()
    assert all(p["already_on_role"] for p in preview["candidates"])

    dist = (await client.get(f"/v1/hiring-goals/{goal_id}/distribution")).json()
    assert {"key": "greenhouse_import", "label": "Greenhouse", "count": 3} in dist["sources"]

    assert (await client.delete("/v1/integrations/greenhouse")).json()["connected"] is False
    gone = await client.get("/v1/integrations/greenhouse/jobs")
    assert gone.status_code == 409


async def test_only_an_admin_connects_greenhouse(app, client, fake_greenhouse) -> None:
    from httpx import ASGITransport, AsyncClient

    await register_user(client, email="admin@gh2.example.com", organization_name="GH2")
    invite = (await client.post("/v1/team/invitations", json={"email": "rec@gh2.example.com", "role": "recruiter"})).json()
    token = invite["invite_url"].rsplit("/", 1)[-1]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as member:
        accepted = await member.post(f"/v1/invitations/{token}/accept", json={"name": "Rec", "password": "password123"})
        assert accepted.status_code == 200
        res = await member.put("/v1/integrations/greenhouse", json={"client_id": "abcd", "client_secret": "s3cret-value"})
        assert res.status_code == 403
        assert (await member.get("/v1/integrations/greenhouse")).json()["can_manage"] is False


# ------------------------------------------------------------ outside interviewers


async def _candidate_on_search(client, session_factory) -> tuple[str, str]:
    goal_id = await _publish(client, session_factory, "Product Engineer")
    slug = await _published_slug(client, session_factory, goal_id)
    assert (await _apply(client, slug, "cand@example.com")).status_code == 201
    async with session_factory() as s:
        app_id = (await s.execute(select(CandidateApplication.id))).scalar_one()
    return goal_id, str(app_id)


async def test_outside_interviewer_feedback_link(app, client, session_factory) -> None:
    await register_user(client, email="a@fb.example.com", organization_name="FB Co")
    _, app_id = await _candidate_on_search(client, session_factory)

    res = await client.post(f"/v1/applications/{app_id}/feedback-requests",
                            json={"reviewer_name": "Dev Hiring Manager", "reviewer_email": "Dev@Partner.example.com",
                                  "interview_type": "Technical"})
    assert res.status_code == 201, res.text
    created = res.json()
    assert created["status"] == "open" and created["reviewer_email"] == "dev@partner.example.com"
    assert created["email_state"] == "failed"  # no email provider in tests: said plainly, link still returned
    token = created["link"].rsplit("/", 1)[1]
    async with session_factory() as s:
        stored = (await s.execute(select(InterviewFeedbackRequest.token_hash))).scalar_one()
    assert token not in stored

    dup = await client.post(f"/v1/applications/{app_id}/feedback-requests",
                            json={"reviewer_name": "Dev", "reviewer_email": "dev@partner.example.com"})
    assert dup.status_code == 409

    public = await client.get(f"/v1/public/feedback/{token}")
    view = public.json()
    assert view["status"] == "open" and view["candidate_name"] == "Asha Rao"
    assert view["role_title"] and view["organization_name"] == "FB Co"
    assert [r["name"] for r in view["requirements"]] == ["Python backend development"]
    for leaked in ("cand@example.com", "eligib", "lane", "evidence"):
        assert leaked not in public.text

    req_id = view["requirements"][0]["id"]
    empty = await client.post(f"/v1/public/feedback/{token}", json={"recommendation": "recommend"})
    assert empty.status_code == 422
    bad_req = await client.post(f"/v1/public/feedback/{token}", json={
        "recommendation": "recommend", "ratings": [{"requirement_id": "00000000-0000-0000-0000-000000000000", "name": "x", "rating": 3}]})
    assert bad_req.status_code == 422
    ok = await client.post(f"/v1/public/feedback/{token}", json={
        "recommendation": "strongly_recommend", "strengths": "Clear on trade-offs",
        "ratings": [{"requirement_id": req_id, "name": "anything", "rating": 4, "note": "Designed a queue"}],
    })
    assert ok.status_code == 201, ok.text
    assert (await client.post(f"/v1/public/feedback/{token}", json={"recommendation": "recommend", "strengths": "x"})).status_code == 410
    assert (await client.get(f"/v1/public/feedback/{token}")).json()["status"] == "submitted"

    async with session_factory() as s:
        fb = (await s.execute(select(InterviewFeedback))).scalar_one()
    assert fb.source == "external_link" and fb.status == "submitted" and fb.interviewer_name == "Dev Hiring Manager"
    assert fb.ratings[0]["name"] == "Python backend development"  # the role's name, not the client's

    listed = (await client.get(f"/v1/applications/{app_id}/feedback")).json()
    assert listed[0]["source"] == "external_link"
    assert listed[0]["entered_by"] == "Dev Hiring Manager (through a feedback link)"
    assessment = (await client.get(f"/v1/applications/{app_id}/interview-assessment")).json()
    assert "Dev Hiring Manager" in json.dumps(assessment)
    requests = (await client.get(f"/v1/applications/{app_id}/feedback-requests")).json()
    assert requests[0]["status"] == "submitted" and requests[0]["feedback_id"] == str(fb.id)


async def test_cancelled_resent_and_erased_links_stop_working(app, client, session_factory) -> None:
    await register_user(client, email="a@fb2.example.com", organization_name="FB2")
    _, app_id = await _candidate_on_search(client, session_factory)
    first = (await client.post(f"/v1/applications/{app_id}/feedback-requests",
                               json={"reviewer_name": "Ana", "reviewer_email": "ana@partner.example.com"})).json()
    old_token = first["link"].rsplit("/", 1)[1]
    resent = (await client.post(f"/v1/feedback-requests/{first['id']}/resend")).json()
    new_token = resent["link"].rsplit("/", 1)[1]
    assert (await client.get(f"/v1/public/feedback/{old_token}")).status_code == 404
    assert (await client.get(f"/v1/public/feedback/{new_token}")).json()["status"] == "open"

    assert (await client.post(f"/v1/feedback-requests/{first['id']}/cancel")).json()["status"] == "cancelled"
    view = (await client.get(f"/v1/public/feedback/{new_token}")).json()
    assert view["status"] == "cancelled" and view["candidate_name"] is None and view["requirements"] == []

    second = (await client.post(f"/v1/applications/{app_id}/feedback-requests",
                                json={"reviewer_name": "Bo", "reviewer_email": "bo@partner.example.com"})).json()
    token = second["link"].rsplit("/", 1)[1]
    async with session_factory() as s:
        cand_id = (await s.execute(select(Candidate.id))).scalar_one()
    erased = await client.post(f"/v1/candidates/{cand_id}/erase", json={"confirm": True})
    assert erased.status_code == 200, erased.text
    assert (await client.get(f"/v1/public/feedback/{token}")).json()["status"] == "cancelled"
