"""Regression tests for the end-to-end browser test of December 2026 (B1 to B15)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.test_candidate_journey import seed
from tests.test_interview_set import book
from tests.test_interviewer_link import confirm, judged, token_of
from recruiter_ai.communication.email import screening_email_text
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.journey import Interview
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.models.search_room import TwinConversation, TwinMessage
from recruiter_ai.domain.shown_evidence import supporting
from recruiter_ai.intelligence.explanation import check_note, compose_explanation, credit_answers, readable
from recruiter_ai.intelligence.generate_job import generate_public_job
from recruiter_ai.intelligence.recruiter_words import company_context, only_what_was_asked, without_unsaid_claims
from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM, PublicJobDraftResult

DRAFT = {"public_title": "Data Analyst", "public_description": "Own the weekly numbers.", "location": "Pune"}


# ── B1: the recruiter's draft is theirs ──────────────────────────────────

async def _drafted(client, session_factory, org: str) -> dict:
    s = await seed(client, session_factory, org)
    async with session_factory() as ss:
        (await ss.get(HiringGoal, UUID(s["goal_id"]))).status = "job_drafted"
        await ss.commit()
    return s


async def test_b1_a_draft_is_kept_as_the_recruiter_edits_it(client, session_factory) -> None:
    s = await _drafted(client, session_factory, "b1keep")
    url = f"/v1/hiring-goals/{s['goal_id']}/public-job/draft"
    assert (await client.put(url, json=DRAFT)).status_code == 200
    edited = {**DRAFT, "public_title": "Senior Data Analyst", "public_description": "My own words."}
    assert (await client.put(url, json=edited)).status_code == 200
    goal = (await client.get(f"/v1/hiring-goals/{s['goal_id']}")).json()
    assert goal["status"] == "job_drafted" and goal["title"] == "Senior Data Analyst"
    assert goal["public_job"]["public_description"] == "My own words." and goal["public_job"]["updated_at"]
    async with session_factory() as ss:
        [job] = (await ss.execute(select(PublicJob))).scalars().all()
        assert job.published_at is None


async def test_b1_a_confirmed_job_is_not_overwritten_by_a_late_save(client, session_factory) -> None:
    s = await seed(client, session_factory, "b1late")  # already published
    res = await client.put(f"/v1/hiring-goals/{s['goal_id']}/public-job/draft", json=DRAFT)
    assert res.status_code == 409


async def test_b1_another_organization_cannot_touch_the_draft(client, session_factory) -> None:
    s = await _drafted(client, session_factory, "b1mine")
    await seed(client, session_factory, "b1theirs")  # signs in as the other organization
    assert (await client.put(f"/v1/hiring-goals/{s['goal_id']}/public-job/draft", json=DRAFT)).status_code == 404


class _Writes:
    def __init__(self, **draft):
        self.draft = PublicJobDraftResult(**draft)

    async def complete_structured(self, *_, **__):
        return SimpleNamespace(output=self.draft)


def _role():
    goal = SimpleNamespace(id=uuid4(), title="Data Analyst", description_raw="I need a Data Analyst in Pune. They must have written SQL at work.")
    return goal, SimpleNamespace(function_label="Data", seniority=None, summary=None)


async def test_b1_a_revision_changes_only_the_sections_it_names() -> None:
    current = {"title": "Data Analyst", "about_role": "My own words.", "responsibilities": ["Mine"], "qualifications": ["SQL"],
               "skills": ["SQL"], "nice_to_have": [], "company_context": None, "why_this_role": None}
    llm = _Writes(title="Other title", about_role="Rewritten.", responsibilities=["Theirs"], qualifications=["SQL"],
                  skills=["SQL"], nice_to_have=["Looker"], changed_sections=["nice_to_have", "skills"])
    out = await generate_public_job(*_role(), [], llm, messages=[], current=current)
    assert (out.title, out.about_role, out.responsibilities) == ("Data Analyst", "My own words.", ["Mine"])
    assert out.nice_to_have == ["Looker"] and out.changed_sections == ["nice_to_have"]  # skills came back the same


# ── B3: nothing about the company that the recruiter didn't say ──────────

async def test_b3_invented_company_facts_never_reach_the_draft() -> None:
    llm = _Writes(title="Data Analyst", about_role="You will own reporting. We are a fast-growing company.",
                  company_context="We are a growing technology company with a collaborative culture.", company_quotes=["growing technology company"])
    out = await generate_public_job(*_role(), [], llm)
    assert out.company_context is None
    assert out.about_role == "You will own reporting."


def test_b3_what_the_recruiter_said_about_the_company_stays() -> None:
    words = "We are a fast-growing company that sells payroll software to schools."
    assert company_context("We sell payroll software to schools.", ["sells payroll software to schools"], words) == "We sell payroll software to schools."
    assert without_unsaid_claims("We are a fast-growing company.", words) == "We are a fast-growing company."


def test_b3_praise_for_the_client_or_the_pay_that_nobody_gave_stays_off_the_page() -> None:
    """172: written for "my SaaS client in London", and published under the agency's name."""
    said = "my SaaS client in London is after an AE. 60-75k base plus commission, 3 days in the office"
    for line in ("Join an innovative SaaS client in London.", "We offer a great base salary plus commission.",
                 "A competitive package awaits.", "Enjoy a collaborative hybrid work model."):
        assert without_unsaid_claims(f"You will sell HR software. {line}", said) == "You will sell HR software."
    assert without_unsaid_claims("A competitive package awaits.", "offer a competitive package") == "A competitive package awaits."
    assert without_unsaid_claims("Build innovative pricing tools with the sales team.", said) == "Build innovative pricing tools with the sales team."


# ── B8: a must-have is something the recruiter asked for ─────────────────

def _asks(name, quote=None, description=""):
    return IdealCandidateCharacteristicLLM(name=name, description=description, importance="must_have", source="explicit", recruiter_quote=quote)


def test_b8_only_what_was_asked_for_is_a_must_have() -> None:
    words = ("I need a Data Analyst in Pune, working from the office, full time. They must have written SQL at work. "
             "Power BI is a must too. Mid-level, 2 to 4 years. No other requirements.")
    kept = only_what_was_asked([
        _asks("SQL at work", "must have written SQL at work"),
        _asks("Power BI"),
        _asks("Stakeholder communication", "good communicator"),  # a quote nobody wrote
        _asks("Based in Pune", "Data Analyst in Pune"),  # where the job is, not what they insisted on
        _asks("5+ years of experience", None, "At least 5 years"),
    ], words)
    assert {c.name: c.importance for c in kept} == {
        "SQL at work": "must_have", "Power BI": "must_have", "Stakeholder communication": "preferred", "Based in Pune": "preferred"}


def test_b8_a_place_the_recruiter_insists_on_is_a_must_have() -> None:
    [c] = only_what_was_asked([_asks("Based in Pune", "must be based in Pune")], "They must be based in Pune.")
    assert c.importance == "must_have"


# ── B2: a quote stands beside a verdict only if it says the same ─────────

def _row(state, verified=True):
    return SimpleNamespace(state=state, verified=verified)


def test_b2_a_line_that_settles_nothing_is_never_shown_as_proof() -> None:
    skills_line, answer, against = _row("unknown"), _row("supported"), _row("absent")
    assert supporting([skills_line, answer, against, _row("supported", verified=False)], "supported") == [answer]
    assert supporting([skills_line, against], "supported") == []
    assert supporting([skills_line, answer, against], "absent") == [against]
    assert supporting([skills_line, answer], "unknown") == []
    close = _row("adjacent")
    assert supporting([close, answer], "supported") == [answer] and supporting([close], "supported") == [close]


# ── B5: a confirmed card stays confirmed ─────────────────────────────────

async def _card(client, session_factory, s, **over) -> dict:
    """A saved Twin reply that asks the recruiter to confirm a note."""
    me = (await client.get("/v1/auth/me")).json()
    card = {"type": "action_confirmation", "action_type": "add_note", "candidate_id": str(uuid4()), "application_id": s["app_id"],
            "candidate_name": "Asha Testcase", "action_payload": {"note": "Call after 6pm"}, "reasoning": "r", **over}
    async with session_factory() as ss:
        chat = TwinConversation(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), user_id=UUID(me["user_id"]), message_count=2)
        ss.add(chat)
        await ss.flush()
        msg = TwinMessage(organization_id=UUID(s["org_id"]), conversation_id=chat.id, role="assistant", content="c",
                          message_type="structured", intent="action_add_note", blocks=[{"type": "text", "content": "Here it is."}, card])
        ss.add(msg)
        await ss.commit()
        return {"chat": str(chat.id), "body": {**{k: card[k] for k in ("candidate_id", "application_id", "action_type", "action_payload")},
                                               "message_id": str(msg.id), "block_index": 1}}


async def test_b5_confirming_twice_saves_one_note_and_the_chat_remembers(client, session_factory) -> None:
    s = await seed(client, session_factory, "b5note")
    card = await _card(client, session_factory, s)
    url = f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/actions/execute"
    results = await asyncio.gather(*(client.post(url, json=card["body"]) for _ in range(3)))
    assert [r.status_code for r in results] == [200] * 3
    assert sum(bool(r.json().get("already")) for r in results) == 2
    assert len((await client.get(f"/v1/applications/{s['app_id']}/notes")).json()) == 1
    reopened = (await client.get(f"/v1/search-room/twin/conversations/{card['chat']}")).json()["messages"][0]["blocks"]
    assert reopened[1]["outcome"] == "recorded" and reopened[0] == {"type": "text", "content": "Here it is."}


async def test_b5_a_decision_card_records_once_and_what_it_showed(client, session_factory) -> None:
    s = await seed(client, session_factory, "b5decide")
    card = await _card(client, session_factory, s, action_type="update_stage", action_payload={"action": "hold", "reason": "waiting"})
    url = f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/actions/execute"
    first = await client.post(url, json={**card["body"], "action_payload": {"action": "reject", "reason": "tampered"}})
    assert first.status_code == 200 and first.json()["decision"]["action"] == "hold"
    assert (await client.post(url, json=card["body"])).json() == {"status": "recorded", "already": True}


async def test_b5_not_now_is_remembered_and_cards_are_private(client, session_factory) -> None:
    s = await seed(client, session_factory, "b5no")
    card = await _card(client, session_factory, s)
    base = f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/actions"
    where = {"message_id": card["body"]["message_id"], "block_index": 1}
    assert (await client.post(f"{base}/dismiss", json=where)).json() == {"status": "dismissed"}
    blocks = (await client.get(f"/v1/search-room/twin/conversations/{card['chat']}")).json()["messages"][0]["blocks"]
    assert blocks[1]["outcome"] == "dismissed"
    assert (await client.get(f"/v1/applications/{s['app_id']}/notes")).json() == []
    assert (await client.post(f"{base}/dismiss", json={**where, "block_index": 0})).status_code == 404
    other = await seed(client, session_factory, "b5other")
    stolen = await client.post(f"/v1/hiring-goals/{other['goal_id']}/search-room/twin/actions/execute", json=card["body"])
    assert stolen.status_code == 404


# ── B6: the interviewer is told what the round is for ────────────────────

async def test_b6_the_interviewer_link_names_what_the_round_covers(client, session_factory) -> None:
    s = await seed(client, session_factory, "b6covers")
    await judged(session_factory, s, "supported")  # nothing left to ask, so there are no questions
    async with session_factory() as ss:
        req = (await ss.execute(select(Requirement))).scalars().one()
        (await ss.get(HiringGoal, UUID(s["goal_id"]))).interview_plan = [
            {"id": "r1", "name": "Technical", "duration_minutes": 45, "covers": [str(req.stable_id), str(uuid4())]}]
        await ss.commit()
    mails = await confirm(client, session_factory, await book(client, s, plan_step="r1"))
    view = (await client.get(f"/v1/public/feedback/{token_of(mails['dev@example.com'])}")).json()
    assert view["questions"] == [] and view["covers"] == ["Python"]


async def test_b6_without_a_plan_nothing_is_claimed(client, session_factory) -> None:
    s = await seed(client, session_factory, "b6none")
    mails = await confirm(client, session_factory, await book(client, s))
    assert (await client.get(f"/v1/public/feedback/{token_of(mails['dev@example.com'])}")).json()["covers"] == []
    async with session_factory() as ss:
        assert (await ss.execute(select(Interview))).scalars().one().plan_step is None


# ── B9, B10, B11, B14: plain words, and nothing that didn't happen ───────

def test_b9_audit_notes_are_not_read_out() -> None:
    stored = ("Not progressing on the evidence. Judged absent: PostgreSQL. Must-have requirement 'PostgreSQL' is absent from candidate profile."
              " [Downgraded from supported: no verified span] Twin's note: They are ineligible.")
    assert readable(stored) == "Not a match on the evidence. Judged absent: PostgreSQL."
    assert readable(None) == ""
    assert readable('{"event_type": "role_fit_investigated", "absent_requirements": ["React"]}') == (
        "I read them against the confirmed requirements.")


def test_b10_the_twin_gives_a_view_and_never_calls_anyone_ineligible() -> None:
    text = compose_explanation(lane="3", eligibility_reason="Must-have requirement 'Go' is contradicted by evidence.",
                               must_haves=[("Go", "contradicted")], function_state={})
    assert text.startswith("Not a match on the evidence.") and text.count("Go") == 1
    assert check_note("This person is ineligible.", lane="3", must_haves=[("Go", "contradicted")])


def test_b11_what_an_answer_settled_is_credited_to_the_answer() -> None:
    text = compose_explanation(lane="1", eligibility_reason="", must_haves=[("SQL", "supported"), ("PostgreSQL", "supported")],
                               function_state={}, from_answers={"PostgreSQL"})
    assert "Shown in the resume: SQL." in text and "Shown in their answer: PostgreSQL." in text


@pytest.mark.parametrize(("stored", "names", "now"), [
    ("OK. Shown in the resume: SQL, PostgreSQL.", {"PostgreSQL"}, "OK. Shown in their answer: PostgreSQL. Shown in the resume: SQL."),
    ("OK. Shown in the resume: PostgreSQL, SQL. Partly shown: Go.", {"PostgreSQL"}, "OK. Shown in their answer: PostgreSQL. Shown in the resume: SQL. Partly shown: Go."),
    ("OK. Shown in the resume: PostgreSQL. Partly shown: Go.", {"PostgreSQL"}, "OK. Shown in their answer: PostgreSQL. Partly shown: Go."),
    ("OK. Shown in the resume: SQL. Partly shown: Go.", {"Go"}, "OK. Shown in the resume: SQL. Partly shown: Go."),
    ("OK.", {"Go"}, "OK."),
])
def test_b11_an_older_read_is_put_right(stored, names, now) -> None:
    assert credit_answers(stored, names) == now


# ── B13: the recruiter approves the email they were shown ────────────────

def test_b13_the_preview_is_the_email() -> None:
    subject, shown = screening_email_text("Asha Testcase", "Backend Engineer", "Acme", link="[their private link]")
    sent_subject, sent = screening_email_text("Asha Testcase", "Backend Engineer", "Acme", link="https://x.example.com/s/t")
    assert subject == sent_subject and shown.replace("[their private link]", "https://x.example.com/s/t") == sent


# ── B15: a role that isn't set up can't be copied ────────────────────────

@pytest.mark.parametrize("status", ["draft", "job_drafted"])
async def test_b15_an_unfinished_role_is_not_copied(client, session_factory, status) -> None:
    s = await _drafted(client, session_factory, f"b15{status}".replace("_", ""))
    await client.put(f"/v1/hiring-goals/{s['goal_id']}/public-job/draft", json=DRAFT)
    async with session_factory() as ss:
        (await ss.get(HiringGoal, UUID(s["goal_id"]))).status = status
        await ss.commit()
    assert (await client.post(f"/v1/hiring-goals/{s['goal_id']}/copy")).status_code == 409


# ── Asked who is missing something, the cards are the people missing it ──

@pytest.mark.parametrize(("query", "missing"), [
    ("Who is missing PostgreSQL?", True), ("Who lacks PostgreSQL?", True), ("Which candidates don't have PostgreSQL?", True),
    ("Who has PostgreSQL?", False), ("How many candidates show PostgreSQL?", False),
])
def test_who_is_missing_is_read_as_the_people_without_it(query, missing) -> None:
    from recruiter_ai.twin.search_room import criteria

    asked = criteria.read(query)
    assert asked is not None and asked.subject == "postgresql" and asked.missing is missing
