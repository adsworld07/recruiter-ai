"""Section 4 (recruiter simulation, 17 Dec 2026): small things that confused the recruiter."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import text

from tests.conftest import register_user
from tests.test_candidate_journey import INTERVIEW, approve, future_slots, reject, run_send, seed
from tests.test_sim_p02_reschedule import booked, one, reschedule
from tests.test_uploads_and_rate_limits import PDF
from recruiter_ai.communication.email import screening_email_text
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.ideal_candidates import CandidateCharacteristic, IdealCandidate

WHO = {"role_title": "Backend Engineer", "organization": "TalentBridge", "sender": "Rina"}


# ------------------------------------------------------- names as people write them


@pytest.mark.parametrize("typed, greeted", [
    ("ARJUN NAIR", "Arjun"), ("suresh babu patil", "Suresh"), ("Meera Iyer", "Meera"), ("McDonald Roy", "McDonald"),
    ("AJ Kumar", "AJ"), ("ANNE-MARIE D'SOUZA", "Anne-Marie"), ("O'NEIL X", "O'Neil"), ("", "there"), ("李 雷", "李"),
])
def test_first_names_are_not_shouted(typed, greeted) -> None:
    assert cm.first_name(typed) == greeted


def test_every_greeting_uses_the_tidied_name() -> None:
    from recruiter_ai.domain.acknowledgements import safe_first_name

    assert safe_first_name("ARJUN NAIR") == "Arjun" and safe_first_name("www.x.com") == "there"
    _, body = screening_email_text("suresh babu", "Backend Engineer", "TalentBridge", link="L")
    assert body.startswith("Hi Suresh,")


# -------------------------------------------- "thank you for applying" only if they did


async def _applied(session_factory, app_id: str) -> None:
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(app_id))
        app.source, app.channel = "public_application", "job_page"
        await ss.commit()


@pytest.mark.parametrize("applied", [False, True])
async def test_emails_thank_people_for_applying_only_if_they_did(client, session_factory, applied) -> None:
    s = await seed(client, session_factory, f"s4g{int(applied)}")
    if applied:
        await _applied(session_factory, s["app_id"])
    invite = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()["invitation"]
    note = (await client.post(f"/v1/applications/{s['app_id']}/messages", json={})).json()
    await reject(client, s["app_id"])
    no = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    words = " ".join([invite["body"], note["subject"], no["subject"], no["body"]]).lower()
    assert ("thank you for applying" in words and "your application" in words) is applied
    if not applied:
        assert "appl" not in words
        assert "not to move forward" in words and "Backend Engineer" in no["subject"]


def test_the_screening_subject_does_not_assume_an_application() -> None:
    subject, _ = screening_email_text("Asha", "Backend Engineer", "TalentBridge", link="L")
    assert subject == "A question about the Backend Engineer role"


# ------------------------------------------------------- the sign-off comes last


def test_the_sign_off_comes_after_the_details() -> None:
    _, body = cm.invitation_draft(candidate_name="Asha", interview_type="Technical", rescheduled=False, **WHO)
    text = cm.render_text(body, "When: Monday 11:00", "https://x.example/i/1", "Choose a time")
    order = [text.index(p) for p in ("Hi Asha", "Monday 11:00", "Choose a time", "Kind regards")]
    assert order == sorted(order) and text.endswith("Kind regards,\nRina\nTalentBridge")
    email = cm.candidate_email(kind="interview_invitation", subject="S", body=body, fixed_block="When: Monday 11:00",
                               link="https://x.example/i/1", organization="TalentBridge", app_url="https://x.example")
    html = email.html[email.html.index("<h1"):]  # after the line an inbox shows, which names the time too
    order = [html.index(p) for p in ("Hi Asha", "Monday 11:00", "Choose a time", "Kind regards")]
    assert order == sorted(order)


def test_a_body_without_our_sign_off_is_left_as_written() -> None:
    assert cm.render_text("Hi Asha,\n\nSee you.", "When: Monday") == "Hi Asha,\n\nSee you.\n\nWhen: Monday"
    # The recruiter's P.S. stays under their name.
    body = "Hi,\n\nKind regards,\nRina\n\nPS: bring a laptop"
    assert cm.render_text(body, "When: Monday") == body + "\n\nWhen: Monday"


async def test_the_sent_invitation_ends_with_the_sign_off(client, session_factory) -> None:
    s = await seed(client, session_factory, "s4h")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    assert (await approve(client, made["invitation"])).status_code == 200
    sent = (await run_send(session_factory, made["invitation"]["id"])).send_email.await_args.kwargs
    assert sent["text"].index("/i/") < sent["text"].index("Kind regards")


# ------------------------------------------------------- an interview draft can be corrected


async def test_a_draft_is_corrected_in_one_step(client, session_factory) -> None:
    s = await seed(client, session_factory, "s4i")
    draft = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    assert draft["interview"]["can_correct"] is True
    res = await client.post(f"/v1/interviews/{draft['interview']['id']}/correct",
                            json={**INTERVIEW, "duration_minutes": 60, "slots": future_slots(1, days=5)})
    assert res.status_code == 201, res.text
    new = res.json()
    rows = (await client.get(f"/v1/applications/{s['app_id']}/interviews")).json()
    assert [r["id"] for r in rows if r["status"] == "draft"] == [new["interview"]["id"]]
    assert new["interview"]["duration_minutes"] == 60 and "Interview invitation" in new["invitation"]["subject"]
    # The first email can no longer go out.
    await approve(client, draft["invitation"])
    assert (await run_send(session_factory, draft["invitation"]["id"])).send_email.await_count == 0


async def test_correcting_new_times_leaves_the_interview_standing(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "s4j")
    new = await reschedule(client, old["id"])
    res = await client.post(f"/v1/interviews/{new['interview']['id']}/correct", json={**INTERVIEW, "slots": future_slots(1, days=8)})
    assert res.status_code == 201, res.text
    fixed = res.json()
    assert fixed["interview"]["previous_interview_id"] == old["id"] and "New interview times" in fixed["invitation"]["subject"]
    assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"


async def test_once_approved_it_is_no_longer_a_draft_to_correct(client, session_factory) -> None:
    s = await seed(client, session_factory, "s4k")
    draft = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    assert (await approve(client, draft["invitation"])).status_code == 200
    body = {**INTERVIEW, "slots": future_slots(1, days=5)}
    url = f"/v1/interviews/{draft['interview']['id']}/correct"
    assert (await client.post(url, json=body)).status_code == 409
    assert (await one(client, s["app_id"], draft["interview"]["id"]))["can_correct"] is False
    await run_send(session_factory, draft["invitation"]["id"])
    assert (await client.post(url, json=body)).status_code == 409


async def test_another_workspace_cannot_correct_it(client, session_factory) -> None:
    s = await seed(client, session_factory, "s4l")
    draft = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    await register_user(client, email="r@s4other.example.com", organization_name="Other")
    res = await client.post(f"/v1/interviews/{draft['interview']['id']}/correct", json={**INTERVIEW, "slots": future_slots(1)})
    assert res.status_code == 404


# ------------------------------------------------------- the same file again


async def test_a_resume_already_on_the_role_is_named(client, session_factory) -> None:
    s = await seed(client, session_factory, "s4m")
    url = f"/v1/hiring-goals/{s['goal_id']}/bulk-resume"
    first = (await client.post(url, files=[("files", ("rahul.pdf", PDF + b"r", "application/pdf"))])).json()
    assert len(first["job_ids"]) == 1 and first["duplicates"] == []
    again = (await client.post(url, files=[("files", ("rahul (1).pdf", PDF + b"r", "application/pdf"))])).json()
    assert again["job_ids"] == [] and again["rejected"] == []
    assert again["duplicates"] == [{"filename": "rahul (1).pdf", "candidate_name": None}]


async def test_the_same_resume_for_one_person_says_so(client, session_factory) -> None:
    s = await seed(client, session_factory, "s4n")
    send = lambda: client.post(f"/v1/applications/{s['app_id']}/resume", files={"file": ("cv.pdf", PDF + b"n", "application/pdf")})  # noqa: E731
    assert (await send()).json()["already_here"] is False
    assert (await send()).json()["already_here"] is True


# ------------------------------------------------------- requirements keep their place


async def test_an_edited_requirement_keeps_its_place(client, session_factory) -> None:
    user = await register_user(client, email="r@s4b.example.com", organization_name="s4b")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Role", "description_raw": "R."})).json()["id"]
    org = UUID(user["organization_id"])
    async with session_factory() as ss:
        (await ss.get(HiringGoal, UUID(goal_id))).status = "evaluation_drafted"
        card = IdealCandidate(hiring_goal_id=UUID(goal_id), organization_id=org, version=1, status="draft")
        ss.add(card)
        await ss.flush()
        for n in ("Python", "SQL", "AWS", "Kafka"):
            ss.add(CandidateCharacteristic(organization_id=org, ideal_candidate_id=card.id, name=n, description=n, importance="must_have"))
        await ss.commit()
        # As in a database that has been running for a while: rows are read in the
        # order they lie on disk, where an edited one moves to the end.
        await ss.execute(text("ANALYZE candidate_characteristics"))
        await ss.commit()
    url = f"/v1/hiring-goals/{goal_id}/ideal-candidate"
    chars = (await client.get(url)).json()["characteristics"]
    assert [c["name"] for c in chars] == ["Python", "SQL", "AWS", "Kafka"]
    for i in (0, 2):
        res = await client.patch(f"{url}/characteristics/{chars[i]['stable_id']}", json={"description": "Changed"})
        assert res.status_code == 200, res.text
    await client.post(f"{url}/characteristics", json={"name": "Go", "description": "Go", "importance": "must_have"})
    assert [c["name"] for c in (await client.get(url)).json()["characteristics"]] == ["Python", "SQL", "AWS", "Kafka", "Go"]


# ------------------------------------------------------- who applied


def test_who_counts_as_having_applied() -> None:
    from recruiter_ai.sourcing.invitations import came_to_us

    assert came_to_us(SimpleNamespace(channel="job_page", source="rediscovery"))
    assert came_to_us(SimpleNamespace(channel=None, source="public_application"))
    assert not came_to_us(SimpleNamespace(channel=None, source="csv_import"))
