"""Recruiter run (23 Dec 2026): one person on a role twice.

Nothing linked the two entries, there was no quiet way to close one, and closing
one drafted a rejection to the address of the person just shortlisted (Rahul) and,
later, hired (Olivia).
"""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import select, update

from tests.test_candidate_journey import approve, reject, run_send, seed
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact


async def second_entry(client, session_factory, s, *, email: str | None = "Asha@Example.com", name: str = "Asha Testcase") -> str:
    """As a second resume of the same person arrives: its address is kept, and claimed by the first."""
    app_id = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": name})).json()["application_id"]
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(app_id))
        await ss.execute(update(Candidate).where(Candidate.id == app.candidate_id).values(email=email))
        await ss.commit()
    return app_id


async def decide(client, app_id: str, action: str) -> None:
    res = await client.post(f"/v1/applications/{app_id}/decisions", json={"action": action, "reason": "Because."})
    assert res.status_code == 201, res.text


async def resume(session_factory, app_id: str, text: str) -> None:
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(app_id))
        ss.add(ResumeArtifact(id=uuid4(), organization_id=app.organization_id, candidate_id=app.candidate_id, application_id=app.id,
                              s3_key="k", content_sha256=uuid4().hex * 2, file_name="r.pdf", mime_type="application/pdf",
                              parse_status="success", extracted_text=text))
        await ss.commit()


async def detail(client, app_id: str) -> dict:
    return (await client.get(f"/v1/applications/{app_id}")).json()


async def test_each_entry_names_the_other_and_where_it_stands(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup1")
    copy = await second_entry(client, session_factory, s)
    await decide(client, copy, "advance")
    [other] = (await detail(client, s["app_id"]))["same_person"]
    assert other["application_id"] == copy and other["matched_on"] == "email" and other["same_role"] and other["going_on"]
    assert other["standing"] == "Shortlisted"
    [back] = (await detail(client, copy))["same_person"]
    assert back["application_id"] == s["app_id"]


async def test_the_same_name_and_phone_is_the_same_person_even_with_another_address(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup2")
    copy = await second_entry(client, session_factory, s, email="asha.work@example.com")
    namesake = await second_entry(client, session_factory, s, email="other@example.com")
    await resume(session_factory, s["app_id"], "Asha Testcase\n+91 98765 43210\nPython")
    await resume(session_factory, copy, "ASHA TESTCASE\nMobile: 9876543210\nPython")
    await resume(session_factory, namesake, "Asha Testcase\n+91 98765 43211\nJava")
    [other] = (await detail(client, s["app_id"]))["same_person"]
    assert other["application_id"] == copy and other["matched_on"] == "phone"


async def test_another_workspace_is_never_named(client, session_factory) -> None:
    a = await seed(client, session_factory, "dup3a")
    b = await seed(client, session_factory, "dup3b")
    assert (await detail(client, b["app_id"]))["same_person"] == []
    assert a["app_id"] != b["app_id"]


async def test_closing_the_spare_entry_never_drafts_a_rejection(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup4")
    copy = await second_entry(client, session_factory, s)
    await decide(client, copy, "advance")
    await reject(client, s["app_id"])
    res = await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")
    assert res.status_code == 409 and "same address and is shortlisted" in res.text
    batch = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/rejections/drafts", json={"application_ids": [s["app_id"]]})).json()
    assert batch["drafts"] == [] and len(batch["skipped"]) == 1
    # They are owed nothing, so nothing says they are.
    assert (await detail(client, s["app_id"]))["next_step"]["kind"] != "not_told"
    people = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/rejections")).json()["people"]
    assert people == []


async def test_closing_the_role_never_offers_to_reject_the_person_hired(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup5")
    copy = await second_entry(client, session_factory, s)
    for action in ("advance", "offer_made", "offer_accepted", "hired"):
        await decide(client, copy, action)
    ends = {e["kind"] for e in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/close-check")).json()["loose_ends"]}
    assert "not_told" not in ends
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json={
        "outcome": "filled", "reason": "", "acknowledge_loose_ends": True, "draft_role_closed_emails": True})
    assert res.status_code == 200, res.text
    assert (await client.get(f"/v1/applications/{s['app_id']}/messages")).json() == []
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/rejections")).json()["people"] == []


async def test_a_rejection_approved_before_the_other_entry_went_on_is_not_sent(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup6")
    copy = await second_entry(client, session_factory, s)
    await reject(client, s["app_id"])
    await reject(client, copy)
    drafted = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    await approve(client, drafted)
    current = next(d for d in (await client.get(f"/v1/applications/{copy}/decisions")).json() if d["is_current"])
    await client.post(f"/v1/applications/{copy}/decisions/{current['id']}/undo")
    await decide(client, copy, "advance")
    provider = await run_send(session_factory, drafted["id"])
    [msg] = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()
    assert msg["delivery_state"] != "sent" and "same address" in (msg["error_detail"] or "")
    assert provider is None or provider.send_email.await_count == 0


async def test_two_entries_turned_down_are_told_once(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup7")
    copy = await second_entry(client, session_factory, s)
    await reject(client, s["app_id"])
    await reject(client, copy)
    batch = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/rejections/drafts",
                               json={"application_ids": [copy, s["app_id"]]})).json()
    assert [d["application_id"] for d in batch["drafts"]] == [s["app_id"]]


async def test_the_people_page_says_two_rows_are_one_person(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup8")
    await second_entry(client, session_factory, s)
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bo", "email": "bo@example.com"})
    rows = {p["name"]: p for p in (await client.get("/v1/people")).json()["people"]}
    assert rows["Asha Testcase"]["also_listed"] is True and rows["Bo"]["also_listed"] is False


async def test_a_phone_number_on_the_resume_is_there_to_call(client, session_factory) -> None:
    s = await seed(client, session_factory, "dup9")
    await resume(session_factory, s["app_id"], "Asha Testcase\nBengaluru | asha@example.com | +91 98765 43210\n2018 - 2020 Acme\nISBN: 9306406152")
    assert (await detail(client, s["app_id"]))["phone"] == "+91 98765 43210"
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(s["app_id"]))
        cand = (await ss.execute(select(Candidate).where(Candidate.id == app.candidate_id))).scalar_one()
    assert "phone" not in (cand.normalized_profile or {})  # read when shown, stored nowhere new


async def test_closing_one_entry_settles_the_question_on_the_other(client, session_factory) -> None:
    from recruiter_ai.domain.models.attention import AttentionItem

    s = await seed(client, session_factory, "dup10")
    copy = await second_entry(client, session_factory, s)
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(copy))
        ss.add(AttentionItem(id=uuid4(), organization_id=app.organization_id, hiring_goal_id=app.hiring_goal_id, application_id=app.id,
                             status="open", priority="attention", reason="possible_duplicate",
                             context={"kind": "possible_duplicate", "title": "t", "other_application_ids": [s["app_id"]]}))
        await ss.commit()
    assert (await detail(client, copy))["next_step"]["kind"] == "possible_duplicate"
    await reject(client, s["app_id"])
    assert (await detail(client, copy))["next_step"]["kind"] != "possible_duplicate"


async def test_the_same_person_under_another_address_is_noticed_when_read(client, session_factory) -> None:
    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.twin.runtime import _flag_same_phone

    s = await seed(client, session_factory, "dup11")
    copy = await second_entry(client, session_factory, s, email="asha.work@example.com")
    await resume(session_factory, s["app_id"], "Asha Testcase\n+91 98765 43210")
    await resume(session_factory, copy, "Asha Testcase\n9876543210")
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(copy))
        for _ in range(2):  # reading the resume again asks once
            await _flag_same_phone(ss, await ss.get(Candidate, app.candidate_id), app_id=app.id)
            await ss.commit()
        [item] = (await ss.execute(select(AttentionItem).where(AttentionItem.application_id == app.id))).scalars().all()
    assert item.reason == "possible_duplicate" and item.context["other_application_ids"] == [s["app_id"]]
    assert "98765" not in str(item.context)


async def test_a_spare_entry_asks_to_be_closed_not_to_be_sent_a_question(client, session_factory) -> None:
    """199: the copy of someone already being interviewed still said "I drafted a screening question"."""
    s = await seed(client, session_factory, "dup7")
    copy = await second_entry(client, session_factory, s)
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(copy))
        ss.add(AttentionItem(id=uuid4(), organization_id=app.organization_id, application_id=app.id, hiring_goal_id=app.hiring_goal_id,
                             status="open", priority="attention", reason="screening_approval_required", context={"kind": "screening_approval"}))
        await ss.commit()
    assert (await detail(client, copy))["next_step"]["kind"] == "screening_approval"
    await decide(client, s["app_id"], "advance")
    step = (await detail(client, copy))["next_step"]
    assert step["kind"] == "possible_duplicate" and step["who"] == "you"
    assert step["label"] == "Probably the same person as another entry here, who is shortlisted. Check, then close this one."
    # The entry the recruiter chose is asked nothing of the kind.
    assert (await detail(client, s["app_id"]))["next_step"]["kind"] == "schedule"


async def test_the_copy_of_someone_hired_is_not_left_without_a_decision(client, session_factory) -> None:
    """206: closing the role counted the hired person's second entry as undecided."""
    s = await seed(client, session_factory, "dup8")
    copy = await second_entry(client, session_factory, s)
    await decide(client, copy, "advance")
    ends = {e["kind"] for e in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/close-check")).json()["loose_ends"]}
    assert "undecided" in ends  # shortlisted only: both entries still wait for an answer
    for action in ("offer_made", "offer_accepted", "hired"):
        await decide(client, copy, action)
    ends = {e["kind"] for e in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/close-check")).json()["loose_ends"]}
    assert "undecided" not in ends


async def test_the_person_kept_is_never_turned_down_at_their_other_address(client, session_factory) -> None:
    """Third live pass: the spare entry had another address, so it read "They haven't been told yet"."""
    from recruiter_ai.domain.duplicates import why_not_tell
    s = await seed(client, session_factory, "dup-other-address")
    copy = await second_entry(client, session_factory, s, email="asha.work@example.com")
    namesake = await second_entry(client, session_factory, s, email="other@example.com")
    await resume(session_factory, s["app_id"], "Asha Testcase\n+91 98765 43210\nPython")
    await resume(session_factory, copy, "Asha Testcase\nMobile: 9876543210\nPython")
    await resume(session_factory, namesake, "Asha Testcase\n+91 98765 43211\nJava")
    await decide(client, s["app_id"], "advance")
    for spare in (copy, namesake):
        await decide(client, spare, "reject")
    async with session_factory() as ss:
        why = [await why_not_tell(ss, await ss.get(CandidateApplication, UUID(a))) for a in (copy, namesake)]
    assert why == ["Their other entry on this role has the same name and phone number and is shortlisted, so this email isn't sent.", None]
    assert "haven't been told" not in (await detail(client, copy))["next_step"]["label"]
    assert "haven't been told" in (await detail(client, namesake))["next_step"]["label"]
    # Seen live: "Filled by Harriet" with "Draft their rejection email" to Harriet beside it.
    for action in ("offer_made", "offer_accepted", "hired"):
        await decide(client, s["app_id"], action)
    ends = {e["kind"]: e for e in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/close-check")).json()["loose_ends"]}
    assert [p["application_id"] for p in ends["not_told"]["people"]] == [namesake]
