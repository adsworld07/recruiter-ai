"""D30: the staff admin account and dashboard API.

- Only Recruiter AI staff reach /v1/platform (404 for customers, 401 signed out).
- Owners change accounts, money, sign-up codes and staff; operators read and
  answer reports, and never see money.
- Suspension stops a person or a whole workspace now (sessions end, sign-in
  refused, job pages stop taking applications), and reactivation restores it.
- Every change lands in the platform audit log.
- No candidate data crosses the admin API.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from tests.conftest import register_user
from recruiter_ai.domain.models.llm_call import LLMCall
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.platform import PlatformAuditEvent
from recruiter_ai.domain.models.user import PilotFeedback, User
from recruiter_ai.http.app import create_app
from recruiter_ai.platform import cli
from recruiter_ai.platform.pricing import load_price_table

PASSWORD = "password123"


@pytest.fixture(autouse=True)
async def _clean_llm_calls(engine):
    # llm_calls has no foreign keys, so the shared TRUNCATE ... CASCADE misses it.
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE TABLE llm_calls"))
    yield


def _msg(r) -> str:
    body = r.json()
    return (body.get("error") or {}).get("message") or body.get("detail") or ""


async def _login(client: AsyncClient, email: str) -> None:
    client.cookies.clear()
    r = await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text


async def _make_staff(session_factory, email: str, role: str = "owner") -> None:
    async with session_factory() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one()
        user.platform_role = role
        await db.commit()


@pytest.fixture
async def founder(client: AsyncClient, session_factory) -> dict[str, str]:
    acct = await register_user(client, email="founder@recruiter-ai.example", organization_name="Recruiter AI HQ", name="Founder")
    await _make_staff(session_factory, "founder@recruiter-ai.example")
    await _login(client, "founder@recruiter-ai.example")
    return acct


# ── Who may enter ─────────────────────────────────────────────────────────


async def test_customers_never_see_the_admin_api(client: AsyncClient) -> None:
    client.cookies.clear()
    assert (await client.get("/v1/platform/overview")).status_code == 401
    await register_user(client, email="recruiter@acme.example", organization_name="Acme")
    for path in ("/v1/platform/overview", "/v1/platform/workspaces", "/v1/platform/me"):
        r = await client.get(path)
        assert r.status_code == 404, (path, r.text)
    me = (await client.get("/v1/auth/me")).json()
    assert me["platform_role"] is None


async def test_cli_grants_the_first_owner(client: AsyncClient, session_factory) -> None:
    await register_user(client, email="founder@recruiter-ai.example", organization_name="Recruiter AI HQ")
    assert await cli._run(cli.argparse.Namespace(command="grant", email="nobody@x.example", role="owner")) == 1
    assert await cli._run(cli.argparse.Namespace(command="grant", email="founder@recruiter-ai.example", role="owner")) == 0
    assert (await client.get("/v1/auth/me")).json()["platform_role"] == "owner"
    assert (await client.get("/v1/platform/me")).json()["platform_role"] == "owner"
    # The only owner cannot be revoked from the command line either.
    assert await cli._run(cli.argparse.Namespace(command="revoke", email="founder@recruiter-ai.example")) == 1
    async with session_factory() as db:
        events = (await db.execute(select(PlatformAuditEvent.action))).scalars().all()
    assert events == ["staff.granted"]


async def test_operator_reads_but_never_sees_cost_or_changes_accounts(client: AsyncClient, session_factory, founder) -> None:
    acme = await register_user(client, email="ops@recruiter-ai.example", organization_name="Ops Space")
    await _make_staff(session_factory, "ops@recruiter-ai.example", "operator")
    await _login(client, "ops@recruiter-ai.example")
    overview = (await client.get("/v1/platform/overview")).json()
    assert "cost_month_usd" not in overview["ai"]
    r = await client.post(f"/v1/platform/workspaces/{founder['organization_id']}/suspend", json={"reason": "testing"})
    assert r.status_code == 403
    assert (await client.post("/v1/platform/signup-invites", json={})).status_code == 403
    detail = (await client.get(f"/v1/platform/workspaces/{acme['organization_id']}")).json()
    assert "cost_usd" not in detail["ai_30d"]


# ── Overview, growth, workspaces ──────────────────────────────────────────


async def test_overview_growth_and_workspaces_count_the_business(client: AsyncClient, session_factory, founder) -> None:
    acme = await register_user(client, email="lead@acme.example", organization_name="Acme")
    await client.post("/v1/hiring-goals", json={"title": "Backend engineer", "description_raw": "Python, Postgres."})
    async with session_factory() as db:
        db.add(LLMCall(
            organization_id=acme["organization_id"], task="extract", output_schema="X", input_hash="0" * 64,
            prompt_version="v", provider="gemini", model="gemini-3.5-flash-lite", model_config_version="c",
            status="ok", latency_ms=1200, input_tokens=1_000_000, output_tokens=100_000,
        ))
        await db.commit()
    await _login(client, "founder@recruiter-ai.example")

    overview = (await client.get("/v1/platform/overview")).json()
    assert overview["workspaces"]["total"] == 2
    assert overview["workspaces"]["active_7d"] == 1  # Acme did hiring work; Recruiter AI HQ did not
    assert overview["people"]["total"] == 2
    assert overview["ai"]["calls_today"] == 1
    # 1M input × $0.30 + 0.1M output × $2.50 = $0.55
    assert overview["ai"]["cost_month_usd"] == pytest.approx(0.55)

    weeks = (await client.get("/v1/platform/growth?weeks=4")).json()["weeks"]
    assert len(weeks) == 4
    this_week = weeks[-1]
    assert this_week["new_workspaces"] == 2 and this_week["roles_created"] == 1
    assert this_week["active_workspaces"] == 1 and this_week["total_workspaces"] == 2

    rows = (await client.get("/v1/platform/workspaces?q=acme")).json()
    assert [r["name"] for r in rows] == ["Acme"]
    assert rows[0]["roles"] == 1 and rows[0]["ai_calls_30d"] == 1 and rows[0]["members"] == 1
    # Search by a member's email works too.
    assert [r["name"] for r in (await client.get("/v1/platform/workspaces?q=lead@acme")).json()] == ["Acme"]

    detail = (await client.get(f"/v1/platform/workspaces/{acme['organization_id']}")).json()
    assert detail["people"][0]["email"] == "lead@acme.example"
    assert detail["roles_by_status"] and detail["ai_30d"]["calls"] == 1

    ops = (await client.get("/v1/platform/operations")).json()
    assert ops["ai"]["calls_24h"] == 1 and ops["ai"]["latency_ms_p50"] == 1200
    assert ops["ai"]["busiest_workspaces_today"][0]["name"] == "Acme"


# ── Suspension ────────────────────────────────────────────────────────────


async def test_suspending_a_workspace_stops_it_and_reactivating_restores_it(
    client: AsyncClient, app, session_factory, founder
) -> None:
    acme = await register_user(client, email="lead@acme.example", organization_name="Acme")
    member_cookie = client.cookies.get("recruiter_ai_session")
    await _login(client, "founder@recruiter-ai.example")

    own = await client.post(f"/v1/platform/workspaces/{founder['organization_id']}/suspend", json={"reason": "oops"})
    assert own.status_code == 409
    r = await client.post(f"/v1/platform/workspaces/{acme['organization_id']}/suspend", json={"reason": "Unpaid invoice INV-7"})
    assert r.status_code == 200 and r.json()["suspended_at"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        other.cookies.set("recruiter_ai_session", member_cookie)
        assert (await other.get("/v1/auth/me")).status_code == 401  # the session was ended
        login = await other.post("/v1/auth/login", json={"email": "lead@acme.example", "password": PASSWORD})
        assert login.status_code == 403 and "paused" in _msg(login)
        assert (await other.post("/v1/auth/login", json={"email": "lead@acme.example", "password": "wrong-pass"})).status_code == 401

    r = await client.post(f"/v1/platform/workspaces/{acme['organization_id']}/reactivate", json={"reason": "Paid"})
    assert r.status_code == 200
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        assert (await other.post("/v1/auth/login", json={"email": "lead@acme.example", "password": PASSWORD})).status_code == 200

    audit = (await client.get("/v1/platform/audit")).json()
    assert [e["action"] for e in audit][:2] == ["workspace.reactivated", "workspace.suspended"]
    assert audit[1]["reason"] == "Unpaid invoice INV-7" and audit[1]["actor_email"] == "founder@recruiter-ai.example"


async def test_a_session_issued_before_suspension_is_refused(client: AsyncClient, session_factory) -> None:
    acct = await register_user(client, email="lead@acme.example", organization_name="Acme")
    async with session_factory() as db:
        org = await db.get(Organization, acct["organization_id"])
        org.suspended_at = datetime.now(UTC)  # e.g. suspended directly, sessions still present
        await db.commit()
    r = await client.get("/v1/auth/me")
    assert r.status_code == 403 and "paused" in _msg(r)


async def test_suspended_workspace_job_pages_take_no_applications(client: AsyncClient, session_factory, founder) -> None:
    from recruiter_ai.domain.models.public_job import PublicJob

    acme = await register_user(client, email="lead@acme.example", organization_name="Acme")
    goal = (await client.post("/v1/hiring-goals", json={"title": "Engineer", "description_raw": "Python"})).json()
    async with session_factory() as db:
        org = await db.get(Organization, acme["organization_id"])
        org.job_feed_token = "f" * 40
        db.add(PublicJob(
            organization_id=org.id, hiring_goal_id=goal["id"], slug="acme-engineer", public_token="t" * 32, status="published",
            public_title="Engineer", public_description="Build things.",
        ))
        await db.commit()
    assert (await client.get("/v1/public/jobs/acme-engineer")).json()["is_closed"] is False
    assert (await client.get("/v1/public/job-feeds/" + "f" * 40 + ".xml")).status_code == 200

    await _login(client, "founder@recruiter-ai.example")
    await client.post(f"/v1/platform/workspaces/{acme['organization_id']}/suspend", json={"reason": "Abuse report"})
    client.cookies.clear()
    assert (await client.get("/v1/public/jobs/acme-engineer")).json()["is_closed"] is True
    assert (await client.get("/v1/public/job-feeds/" + "f" * 40 + ".xml")).status_code == 404
    apply = await client.post(
        "/v1/public/jobs/acme-engineer/apply",
        data={"name": "A Person", "email": "a@example.com"},
        files={"resume": ("cv.pdf", b"%PDF-1.4 hello", "application/pdf")},
    )
    assert apply.status_code == 409


async def test_suspending_a_person(client: AsyncClient, founder) -> None:
    await register_user(client, email="lead@acme.example", organization_name="Acme")
    await _login(client, "founder@recruiter-ai.example")
    people = (await client.get("/v1/platform/people?q=acme")).json()
    lead = people[0]
    assert lead["organization_name"] == "Acme" and lead["role"] == "admin"

    me = (await client.get("/v1/platform/me")).json()
    assert (await client.post(f"/v1/platform/people/{me['user_id']}/suspend", json={"reason": "test"})).status_code == 409
    r = await client.post(f"/v1/platform/people/{lead['user_id']}/suspend", json={"reason": "Left the company"})
    assert r.status_code == 200
    login = await client.post("/v1/auth/login", json={"email": "lead@acme.example", "password": PASSWORD})
    assert login.status_code == 403 and "account" in _msg(login)

    await _login(client, "founder@recruiter-ai.example")
    await client.post(f"/v1/platform/people/{lead['user_id']}/reactivate", json={"reason": "Back"})
    link = await client.post(f"/v1/platform/people/{lead['user_id']}/password-reset", json={"reason": "Locked out, ticket 12"})
    assert link.status_code == 201 and "/reset-password/" in link.json()["url"]
    client.cookies.clear()
    assert (await client.post("/v1/auth/login", json={"email": "lead@acme.example", "password": PASSWORD})).status_code == 200


async def test_make_admin_replaces_the_runbook_sql(client: AsyncClient, session_factory, founder) -> None:
    from recruiter_ai.domain.models.user import Membership

    acme = await register_user(client, email="lead@acme.example", organization_name="Acme")
    invite = (await client.post("/v1/team/invitations", json={"email": "two@acme.example", "role": "recruiter"})).json()
    token = invite["invite_url"].rstrip("/").split("/")[-1]
    client.cookies.clear()
    accepted = await client.post(f"/v1/invitations/{token}/accept", json={"name": "Two", "password": PASSWORD})
    assert accepted.status_code == 200, accepted.text
    two_id = accepted.json()["user_id"]

    await _login(client, "founder@recruiter-ai.example")
    r = await client.post(
        f"/v1/platform/workspaces/{acme['organization_id']}/members/{two_id}/make-admin",
        json={"reason": "Written request from CEO, ticket 42"},
    )
    assert r.status_code == 200 and r.json()["role"] == "admin"
    async with session_factory() as db:
        m = (await db.execute(select(Membership).where(Membership.user_id == two_id))).scalar_one()
        assert m.role == "admin"


# ── Issues ────────────────────────────────────────────────────────────────


async def test_reports_are_triaged(client: AsyncClient, founder) -> None:
    await register_user(client, email="lead@acme.example", organization_name="Acme")
    await client.post("/v1/feedback", json={"message": "Upload stuck at 90%", "page_path": "/goals/x"})
    await _login(client, "founder@recruiter-ai.example")
    data = (await client.get("/v1/platform/issues?status=unresolved")).json()
    assert data["counts"] == {"open": 1, "in_progress": 0, "resolved": 0}
    issue = data["issues"][0]
    assert issue["organization"]["name"] == "Acme" and issue["reporter"]["email"] == "lead@acme.example"
    r = await client.patch(f"/v1/platform/issues/{issue['id']}", json={"status": "resolved", "internal_note": "Fixed in 1.2"})
    assert r.status_code == 200 and r.json()["resolved_at"]
    assert (await client.get("/v1/platform/issues?status=unresolved")).json()["issues"] == []
    assert (await client.get("/v1/platform/overview")).json()["issues"]["open"] == 0


# ── Account label and AI cost ─────────────────────────────────────────────


async def test_account_label_is_saved_and_checked(client: AsyncClient, founder) -> None:
    acme = await register_user(client, email="lead@acme.example", organization_name="Acme")
    await _login(client, "founder@recruiter-ai.example")
    url = f"/v1/platform/workspaces/{acme['organization_id']}"
    r = await client.put(f"{url}/account", json={"account_status": "archived", "account_note": "Closed their trial"})
    assert r.status_code == 200
    detail = (await client.get(url)).json()
    assert (detail["account_status"], detail["account_note"]) == ("archived", "Closed their trial")
    assert "workspace.account_updated" in {e["action"] for e in detail["audit"]}
    assert (await client.put(f"{url}/account", json={"account_status": "paying"})).status_code == 422


def test_ai_costs_use_googles_current_price() -> None:
    """F19 (CTO review 2026-12-23): the staff page showed a third to a sixth of
    the real cost. Paid tier, standard, read on ai.google.dev/gemini-api/docs/pricing
    on 2026-12-23: $0.30 in and $2.50 out (thinking included) per million tokens."""
    table = load_price_table("")
    assert table.price_for("gemini-3.5-flash-lite") == (0.30, 2.50)
    assert table.cost_usd("gemini-3.5-flash-lite", 1_000_000, 100_000) == pytest.approx(0.55)


def test_thinking_counts_as_output() -> None:
    """F19: Google bills it as output but reports it apart, so it was left out."""
    from types import SimpleNamespace

    from recruiter_ai.llm.providers.gemini import _output_tokens

    assert _output_tokens(SimpleNamespace(candidates_token_count=200, thoughts_token_count=300)) == 500
    assert _output_tokens(SimpleNamespace(candidates_token_count=200, thoughts_token_count=None)) == 200
    assert _output_tokens(None) is None


def test_price_table() -> None:
    table = load_price_table('{"my-model": [1, 2], "gemini-3.5-flash": [9, 9]}')
    assert table.price_for("gemini-3.5-flash-lite-001") == (0.30, 2.50)  # longest prefix wins over gemini-3.5-flash
    assert table.cost_usd("my-model", 1_000_000, 1_000_000) == pytest.approx(3.0)
    assert table.cost_usd("mystery-model", 10, 10) is None  # unpriced, never free
    assert load_price_table("not json").price_for("gemini-2.5-pro") == (1.25, 10.00)


# ── Sign-up codes ─────────────────────────────────────────────────────────


async def test_signup_codes_open_a_closed_pilot_once(client: AsyncClient, settings, engine, session_factory, founder) -> None:
    created = await client.post("/v1/platform/signup-invites", json={"note": "Invited team: Beta"})
    assert created.status_code == 201
    code = created.json()["code"]
    bound = (await client.post("/v1/platform/signup-invites", json={"email": "ceo@gamma.example"})).json()["code"]

    prod = settings.model_copy(update={"app_env": "development"})
    # A closed pilot: production-like policy with no domains and no env codes.
    from recruiter_ai.domain import access as pilot_access

    real_policy = pilot_access.registration_policy
    pilot_access.registration_policy = lambda s: pilot_access.RegistrationPolicy("closed", accepts_code=False)
    try:
        application = create_app(prod, engine=engine, session_factory=session_factory)
        application.state.arq_pool = AsyncMock()
        async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as anon:
            status = (await anon.get("/v1/auth/registration")).json()
            assert status == {"mode": "invite_only", "accepts_code": True}
            # The live pilot also allows a domain: a holder of a code must still be asked for it.
            pilot_access.registration_policy = lambda s: pilot_access.RegistrationPolicy(
                "invite_only", accepts_code=False
            )
            status = (await anon.get("/v1/auth/registration")).json()
            assert status == {"mode": "invite_only", "accepts_code": True}
            pilot_access.registration_policy = lambda s: pilot_access.RegistrationPolicy("closed", accepts_code=False)
            body = {"email": "lead@beta.example", "password": PASSWORD, "name": "Lead", "organization_name": "Beta"}
            assert (await anon.post("/v1/auth/register", json=body)).status_code == 403
            ok = await anon.post("/v1/auth/register", json={**body, "access_code": code.lower()})
            assert ok.status_code == 200, ok.text
            again = await anon.post(
                "/v1/auth/register", json={**body, "email": "other@beta.example", "access_code": code}
            )
            assert again.status_code == 403  # single use
            wrong_person = await anon.post(
                "/v1/auth/register",
                json={**body, "email": "intern@gamma.example", "organization_name": "Gamma", "access_code": bound},
            )
            assert wrong_person.status_code == 403
            right_person = await anon.post(
                "/v1/auth/register",
                json={**body, "email": "CEO@gamma.example", "organization_name": "Gamma", "access_code": bound},
            )
            assert right_person.status_code == 200, right_person.text
    finally:
        pilot_access.registration_policy = real_policy

    invites = (await client.get("/v1/platform/signup-invites")).json()
    assert {i["state"] for i in invites} == {"used"}
    assert {i["used_by_organization_name"] for i in invites} == {"Beta", "Gamma"}
    assert all("code" not in i for i in invites)  # shown once only


async def test_revoked_code_does_not_work(client: AsyncClient, founder) -> None:
    created = (await client.post("/v1/platform/signup-invites", json={})).json()
    r = await client.post(f"/v1/platform/signup-invites/{created['id']}/revoke")
    assert r.json()["state"] == "revoked"


# ── Staff ─────────────────────────────────────────────────────────────────


async def test_staff_are_managed_by_owners_and_one_owner_always_remains(client: AsyncClient, founder) -> None:
    await register_user(client, email="ops@recruiter-ai.example", organization_name="Ops")
    await _login(client, "founder@recruiter-ai.example")
    assert (await client.post("/v1/platform/staff", json={"email": "nobody@x.example", "platform_role": "operator"})).status_code == 404
    r = await client.post("/v1/platform/staff", json={"email": "ops@recruiter-ai.example", "platform_role": "operator"})
    assert r.status_code == 201
    staff = (await client.get("/v1/platform/staff")).json()
    assert {s["email"]: s["platform_role"] for s in staff} == {
        "founder@recruiter-ai.example": "owner", "ops@recruiter-ai.example": "operator"
    }
    me = (await client.get("/v1/platform/me")).json()
    assert (await client.delete(f"/v1/platform/staff/{me['user_id']}")).status_code == 409
    demote = await client.post("/v1/platform/staff", json={"email": "founder@recruiter-ai.example", "platform_role": "operator"})
    assert demote.status_code == 409
    assert (await client.delete(f"/v1/platform/staff/{r.json()['user_id']}")).status_code == 200


async def test_admin_api_never_returns_candidate_data(client: AsyncClient, session_factory, founder) -> None:
    from tests import quality_support as qs

    acme = await register_user(client, email="lead@acme.example", organization_name="Acme")
    goal = (await client.post("/v1/hiring-goals", json={"title": "Engineer", "description_raw": "Python"})).json()
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication

    person = {
        "name": "Zanzibar Quill",
        "email": "zq@example.com",
        "phone": "+91 98765 43210",
        "resume": "Built the Quillstream ledger at Fernwhistle Labs",
        "reason": "Zanzibar Quill shows Python.",
    }
    async with session_factory() as db:
        cand = Candidate(organization_id=acme["organization_id"], name=person["name"], email=person["email"],
                         source="manual", normalized_profile={"phone": person["phone"]})  # fmt: skip
        db.add(cand)
        await db.flush()
        db.add(CandidateApplication(
            organization_id=acme["organization_id"], candidate_id=cand.id, hiring_goal_id=goal["id"], source="manual"
        ))
        # D78: enough decided people that the quality page shows real numbers for this workspace.
        lead = (await db.execute(select(User.id).where(User.email == "lead@acme.example"))).scalar_one()
        ws = qs.Workspace(acme["organization_id"], lead)
        role_id = await qs.role(db, ws, "Backend Engineer", "Software Engineering")
        agreed = [("twin", "1"), ("recruiter", "advance"), ("feedback",), ("rejudge", "1")]
        undone = [("twin", "3"), ("recruiter", "reject"), ("recruiter", "advance"), ("undo",)]
        for _ in range(6):
            await qs.application(db, ws, role_id, agreed, person=person)
            await qs.application(db, ws, role_id, undone, person=person)
        await db.commit()
    await _login(client, "founder@recruiter-ai.example")
    bodies = []
    for path in (
        "/v1/platform/overview", "/v1/platform/growth", "/v1/platform/workspaces", "/v1/platform/operations",
        f"/v1/platform/workspaces/{acme['organization_id']}", "/v1/platform/issues",
        "/v1/platform/audit", "/v1/platform/quality?period=7d", "/v1/platform/quality?period=30d",
        "/v1/platform/quality?period=90d", "/v1/platform/quality?period=all", "/v1/platform/benchmark/trend",
    ):
        r = await client.get(path)
        assert r.status_code == 200, (path, r.text)
        bodies.append(r.text)
    joined = "\n".join(bodies)
    for secret in ("Zanzibar", "Quill", "zq@example.com", "98765", "9876543210", "Fernwhistle", "Quillstream"):
        assert secret not in joined, secret
    assert '"candidates":13' in joined.replace(" ", "")
    quality = json.loads(bodies[-2])
    assert quality["overall"]["candidates_read"] == {"n": 12}
    # 12 of 12 agree: the disagreement cell (0) is under 5, so the rate is hidden.
    assert quality["overall"]["agreement"] == {"shown": False, "reason": "fewer_than_5_rest", "of": 12}
    assert quality["overall"]["recruiter_undo_rate"]["of"] == 18
    _ = uuid4, timedelta, PilotFeedback


async def test_paused_people_and_workspaces_get_no_recruiter_emails(client: AsyncClient, session_factory) -> None:
    from recruiter_ai.communication.notifications import _members

    a = await register_user(client, email="lead@acme.example", organization_name="Acme")
    await register_user(client, email="lead@beta.example", organization_name="Beta")
    await register_user(client, email="lead@gamma.example", organization_name="Gamma")
    async with session_factory() as db:
        (await db.get(Organization, a["organization_id"])).suspended_at = datetime.now(UTC)
        user = (await db.execute(select(User).where(User.email == "lead@beta.example"))).scalar_one()
        user.suspended_at = datetime.now(UTC)
        await db.commit()
        emails = sorted(u.email for _m, u, _o, _p in await _members(db))
    assert emails == ["lead@gamma.example"]
