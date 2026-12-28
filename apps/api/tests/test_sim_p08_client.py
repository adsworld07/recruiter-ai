"""Problem 8 (recruiter simulation, 17 Dec 2026): one company name stood for every
client. A role can now have a client, and the recruiter chooses whether candidates
see the name or "our client". Who writes to candidates stays the workspace (D27)."""

from __future__ import annotations

import json
from uuid import UUID, uuid4

import pytest

from tests.conftest import register_user
from tests.test_candidate_journey import INTERVIEW, approve, future_slots, reject, run_send, seed
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.public_job import PublicJob

SECRET = "PayNest"


async def set_client(client, s, name: str | None = SECRET, named: bool = True) -> dict:
    res = await client.put(f"/v1/hiring-goals/{s['goal_id']}/client", json={"name": name, "named": named})
    assert res.status_code == 200, res.text
    return res.json()


async def live(client, session_factory, org: str) -> dict:
    """A published role with a job page."""
    s = await seed(client, session_factory, org)
    s["slug"] = f"backend-{uuid4().hex[:8]}"
    async with session_factory() as ss:
        from datetime import UTC, datetime

        ss.add(PublicJob(
            organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), slug=s["slug"], public_token=uuid4().hex, public_title="Backend Engineer",
            public_description="Build payment services.", location="Bengaluru", status="published", published_at=datetime.now(UTC)))
        (await ss.get(Organization, UUID(s["org_id"]))).job_feed_token = "f" * 32 + org
        await ss.commit()
    s["feed"] = "f" * 32 + org
    return s


async def everything_candidates_see(client, s) -> dict[str, str]:
    """Each text that reaches people outside the workspace, by name."""
    board = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/distribution")).json()
    iv = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(2)})).json()
    page = (await client.get(f"/v1/public/jobs/{s['slug']}")).json()
    await reject(client, s["app_id"])
    return {
        "page": json.dumps(page), "naukri": board["naukri_text"], **{f"share {k}": v for k, v in board["drafts"].items()},
        "invitation": json.dumps(iv["invitation"]), "followups": json.dumps(iv["followups"]),
        "rejection": json.dumps((await client.get(f"/v1/applications/{s['app_id']}/messages/preview")).json()),
        "general": json.dumps((await client.get(f"/v1/applications/{s['app_id']}/messages/preview?kind=general")).json()),
        "acknowledgement": json.dumps((await client.get(f"/v1/hiring-goals/{s['goal_id']}/acknowledgement")).json()),
        "indeed": (await client.get(f"/v1/public/job-feeds/{s['feed']}/indeed.xml")).text,
        "linkedin feed": (await client.get(f"/v1/public/job-feeds/{s['feed']}.xml")).text,
    }


async def test_a_named_client_is_who_the_job_is_with(client, session_factory) -> None:
    s = await live(client, session_factory, "agencya")
    out = await set_client(client, s, "  PayNest \n")
    assert (out["client_name"], out["client_named"]) == ("PayNest", True)
    seen = await everything_candidates_see(client, s)
    missing = {k for k, v in seen.items() if "PayNest" not in v}
    # LinkedIn's own job form has a field for the company; these two fill the others.
    assert missing == {"share linkedin_job_title", "share linkedin_job_description"}
    page = json.loads(seen["page"])
    assert page["company_name"] == "PayNest" and page["hiring_through"] == "agencya"
    assert page["organization_name"] == "agencya"  # who receives their data
    assert page["structured_data"]["hiringOrganization"]["name"] == "PayNest"
    assert "at PayNest" in seen["share whatsapp"] and "agencya" not in seen["share whatsapp"]
    assert "Kind regards,\\nRina Recruiter\\nagencya" in seen["rejection"]


async def test_an_unnamed_client_never_leaks(client, session_factory) -> None:
    s = await live(client, session_factory, "agencyb")
    await set_client(client, s, named=False)
    seen = await everything_candidates_see(client, s)
    assert {k for k, v in seen.items() if SECRET in v} == set()
    page = json.loads(seen["page"])
    assert page["company_name"] == "our client" and page["hiring_through"] == "agencyb"
    assert page["structured_data"]["hiringOrganization"] == "confidential"
    assert "Backend Engineer at our client" in seen["share whatsapp"] and "Our client" in seen["naukri"]
    assert "Backend Engineer role at our client" in seen["rejection"]
    assert "<company>agencyb</company>" in seen["indeed"]  # "our client" is not a company


async def test_without_a_client_nothing_changes(client, session_factory) -> None:
    s = await live(client, session_factory, "agencyc")
    page = (await client.get(f"/v1/public/jobs/{s['slug']}")).json()
    assert page["company_name"] == "agencyc" and page["hiring_through"] is None
    await set_client(client, s)
    cleared = await set_client(client, s, "   ")
    assert cleared["client_name"] is None
    assert (await client.get(f"/v1/public/jobs/{s['slug']}")).json()["company_name"] == "agencyc"


async def test_the_sender_stays_the_workspace(client, session_factory) -> None:
    """D27: the From line and the signature name who is writing."""
    s = await live(client, session_factory, "agencyd")
    await set_client(client, s)
    iv = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(2)})).json()
    assert (await approve(client, iv["invitation"])).status_code == 200
    provider = await run_send(session_factory, iv["invitation"]["id"])
    sent = provider.send_email.await_args.kwargs
    assert sent["from_name"] == "agencyd Hiring" and "Backend Engineer at PayNest" in sent["subject"]
    token = cm.derive_interview_token(UUID(iv["invitation"]["id"]))
    view = (await client.get(f"/v1/i/{token}")).json()
    assert view["organization_name"] == "agencyd" and view["company_name"] == "PayNest"
    await client.post(f"/v1/i/{token}", json={"slot_start": iv["interview"]["slots"][0]["start"]})
    assert "(PayNest)" in (await client.get(f"/v1/i/{token}/calendar.ics")).text


def test_the_screening_email_says_where() -> None:
    from recruiter_ai.communication.email import screening_email_text

    _, body = screening_email_text("Asha Rao", "Backend Engineer", "Agency", link="L", company="PayNest")
    assert "Backend Engineer role at PayNest" in body and "The Agency hiring team" in body
    assert " at " not in screening_email_text("Asha Rao", "Backend Engineer", "Agency", link="L")[1].split("\n\n")[1]


async def test_the_screening_email_shown_is_the_one_sent(client, session_factory) -> None:
    from tests.test_screening_approval import _approve, _base, _seed, provider
    from recruiter_ai.communication import tasks as tasks_module

    s = await _seed(client, session_factory, org="Agency E")
    goal_id = (await client.get(f"/v1/applications/{s['app_id']}")).json()["hiring_goal_id"]
    await set_client(client, {"goal_id": goal_id}, named=False)
    shown = (await client.get(_base(s))).json()[0]
    assert "Backend Engineer role at our client" in shown["email_body"]
    await _approve(client, s)
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    assert mock.await_args.kwargs["company"] == "our client" and mock.await_args.kwargs["from_name"] == "Agency E Hiring"


async def test_it_is_listed_and_private_to_the_workspace(client, session_factory) -> None:
    s = await live(client, session_factory, "agencyf")
    await set_client(client, s, named=False)
    listed = next(g for g in (await client.get("/v1/hiring-goals")).json() if g["id"] == s["goal_id"])
    assert (listed["client_name"], listed["client_named"]) == ("PayNest", False)
    await register_user(client, email="x@p8-intruder.example.com", organization_name="P8 Intruder")
    assert (await client.put(f"/v1/hiring-goals/{s['goal_id']}/client", json={"name": "Mine", "named": True})).status_code == 404
    assert SECRET not in (await client.get("/v1/hiring-goals")).text


@pytest.mark.parametrize("name", ["x" * 121])
async def test_a_name_too_long_is_refused(client, session_factory, name) -> None:
    s = await seed(client, session_factory, "agencyg")
    assert (await client.put(f"/v1/hiring-goals/{s['goal_id']}/client", json={"name": name, "named": True})).status_code == 422
