"""Recruiter run, 24 Dec 2026, sharing the shortlists and starting a new role live (findings 247 to 252)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests.conftest import register_user
from tests.test_e2e_findings import _role, _Writes
from tests.test_role_function_required import CHAT_READY, ROLE_READ, FlakyProvider
from tests.test_sim_p08_client import live, set_client
from recruiter_ai.domain import client_words, clients
from recruiter_ai.domain import compensation as pay
from recruiter_ai.intelligence.generate_job import generate_public_job
from recruiter_ai.intelligence.recruiter_words import already_ranked, not_the_pay


@pytest.mark.parametrize("quote, shown", [
    ("Account Executive, six years, with a year of maternity leave.", "Account Executive, six years"),
    ("Maternity leave (2022 - 2023)", None),
    ("Seven years in sales, including 9 months of parental leave", "Seven years in sales"),
    ("Paternity leave in spring 2024. Led the ledger rebuild", "Led the ledger rebuild"),
    ("• Maternity and childcare.", None),
    ("Parental leave and caregiving", None),
    ("Recovered from an illness; fully back at work.", None),
    # Work about leave stays whole.
    ("Nurse, maternity and childcare wards", "Nurse, maternity and childcare wards"),
    ("Brought a stalled migration back to work", "Brought a stalled migration back to work"),
    ("Childcare", "Childcare"),  # a nanny's skill
    ("Maternity", "Maternity"),  # a midwife's ward
    ("Childcare software for 40 nurseries", "Childcare software for 40 nurseries"),
    ("Processed maternity leave for 300 staff", "Processed maternity leave for 300 staff"),
    ("Wrote the parental leave policy for a bank", "Wrote the parental leave policy for a bank"),
    ("Account Manager (maternity cover)", "Account Manager (maternity cover)"),
])
def test_a_candidates_own_leave_never_reaches_the_client(quote, shown) -> None:
    assert client_words.for_client(quote) == shown


def said(line: str) -> dict[str, str]:
    text = f"ASHA TESTCASE\nPune\n{line}\nBuilt payment services"
    found = pay.from_resume(text)
    for f in found.values():
        assert text[f["start"]:f["start"] + len(f["quote"])] == f["quote"]
    return {k: f["text"] for k, f in found.items()}


@pytest.mark.parametrize("line, expected", [
    ("I'm on 24 LPA and would want 31. 45 days' notice.", {"current_ctc": "24 LPA", "expected_ctc": "31", "notice_period": "45 days"}),
    ("I am on £58k, looking for £66k", {"current_ctc": "£58k", "expected_ctc": "£66k"}),
    ("Currently earning ₹18 lakhs and expecting 23 lakhs.", {"current_ctc": "₹18 lakhs", "expected_ctc": "23 lakhs"}),
    ("Now on €70,000 but I'd need €78,000", {"current_ctc": "€70,000", "expected_ctc": "€78,000"}),
])
def test_both_figures_in_one_plain_sentence_are_read(line, expected) -> None:
    assert said(line) == expected


@pytest.mark.parametrize("line", [
    "I'm on £30k deals and would want 36 of them", "Working on £2m accounts and looking for 40 more", "On 12 lakh users, expecting 20",
])
def test_work_figures_are_still_not_pay(line) -> None:
    assert said(line) == {}


def test_neither_figure_is_left_when_pay_is_hidden() -> None:
    assert pay.without_pay("I'm on 24 LPA and would want 31.") == "[hidden]."


# ------------------------------------------ the client's name stays private (249)


@pytest.mark.parametrize("brief, name", [
    ("need a CSM for my client Tallywise Software, they sell billing software", "Tallywise Software"),
    ("Hiring for our client Kestrel & Vale. Pune, hybrid", "Kestrel & Vale"),
    ("Client: PayNest\nBackend engineer, Go", "PayNest"),
    ("backend engineer for a fintech client in Pune", None),
    ("the client wants someone fast. They sell HR software", None),
    ("my client, London based, needs an AE", None),
    ("my client SaaS company needs an AE", None),
])
def test_the_client_named_in_the_brief_is_heard(brief, name) -> None:
    assert clients.named_in(brief) == name


@pytest.mark.parametrize("text, shown", [
    ("Join Tallywise Software as a CSM in Pune.", "Join our client as a CSM in Pune."),
    ("Tallywise Software sells billing tools. The Tallywise Software team is small.", "Our client sells billing tools. Our client team is small."),
    ("## About\nTallywise Software's customers", "## About\nOur client's customers"),
    ("Work at TALLYWISE SOFTWARE Pvt Ltd.", "Work at our client."),
    ("Know the Tallywise Softwares of this world", "Know the Tallywise Softwares of this world"),
])
def test_a_private_client_is_our_client_everywhere_in_the_text(text, shown) -> None:
    goal = SimpleNamespace(client_name="Tallywise Software", client_named=False)
    assert clients.private(text, goal) == shown
    goal.client_named = True
    assert clients.private(text, goal) == text


def test_a_one_word_client_is_not_an_ordinary_word() -> None:
    goal = SimpleNamespace(client_name="Swift", client_named=False)
    assert clients.private("Swift hires swift thinkers", goal) == "Our client hires swift thinkers"


async def test_the_job_description_keeps_the_client_private_too(client, session_factory) -> None:
    s = await live(client, session_factory, "agencyl5")
    url = f"/v1/hiring-goals/{s['goal_id']}/public-job"
    text = "Join PayNest in Bengaluru. PayNest moves money."
    await client.patch(url, json={"public_title": "Backend Engineer at PayNest", "public_description": text})
    out = await set_client(client, s, named=False)  # said after the page was written
    assert out["public_job"]["public_description"] == "Join our client in Bengaluru. Our client moves money."
    out = (await client.patch(url, json={"public_description": text})).json()  # and typed again later
    assert "PayNest" not in json.dumps(out["public_job"])
    assert "PayNest" not in (await client.get(f"/v1/public/jobs/{s['slug']}")).text
    await set_client(client, s, named=True)
    assert (await client.patch(url, json={"public_description": text})).json()["public_job"]["public_description"] == text


# ------------------------------------------ after the job page is confirmed (250)


async def start(app, client, settings, org: str, said: str, **chat) -> dict:
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway

    class Provider(FlakyProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name) -> str:
            return json.dumps(ROLE_READ if schema_name == "UnderstandResult" else {**CHAT_READY, **chat})

    app.dependency_overrides[get_llm] = lambda: build_gateway(settings, {"gemini": Provider(0)})
    await register_user(client, email=f"a@{org}.example.com", organization_name=org)
    goal = (await client.post("/v1/hiring-goals", json={"title": "New role", "description_raw": said})).json()
    return (await client.post(f"/v1/hiring-goals/{goal['id']}/chat", json={"content": said})).json()


async def test_the_client_in_the_brief_is_on_the_role_and_private(app, client, settings) -> None:
    goal = await start(app, client, settings, "agencym5", "CSM for my client Tallywise Software in Pune")
    assert (goal["client_name"], goal["client_named"]) == ("Tallywise Software", False)
    await client.put(f"/v1/hiring-goals/{goal['id']}/client", json={"name": "PayNest", "named": True})
    again = (await client.post(f"/v1/hiring-goals/{goal['id']}/chat", json={"content": "our client Kestrel Vale is hybrid"})).json()
    assert (again["client_name"], again["client_named"]) == ("PayNest", True)  # what they chose stands


async def test_a_message_after_confirming_says_what_it_can_change(app, client, settings) -> None:
    goal = await start(app, client, settings, "agencyn5", "Backend engineer, Go, Pune")
    url = f"/v1/hiring-goals/{goal['id']}"
    messages = lambda: client.get(f"{url}/messages")  # noqa: E731
    assert "What I'll look for" not in (await messages()).json()[-1]["content"]
    await client.post(f"{url}/public-job/confirm", json={"public_title": "Backend Engineer", "public_description": "Go services."})
    await client.post(f"{url}/chat", json={"content": "Make Kafka a must-have"})
    assert (await messages()).json()[-1]["content"].endswith(
        "I can change the job page from here. What I'll look for changes only in its list, with Edit, Add or Remove.")


# ------------------------------------------ a question already answered (251)


@pytest.mark.parametrize("question, brief, answered", [
    ("How strict should we be about SaaS experience?", "4 years in sales. SaaS experience is a plus", True),
    ("Is Kafka required or preferred?", "Go, Postgres; must have run Kafka in production", True),
    ("Is Kafka required or preferred?", "Go must have, they also use Kafka", False),
    ("Which city is the office in?", "Pune is a plus", False),
])
def test_how_strict_is_not_asked_twice(question, brief, answered) -> None:
    assert already_ranked(question, brief) is answered


async def test_the_answered_question_is_not_shown(app, client, settings) -> None:
    ask = {"id": "c1", "reason": "x", "input_type": "single_select", "options": [], "allow_custom": True}
    goal = await start(app, client, settings, "agencyo5", "AE in London. SaaS is a plus", clarifications=[
        {**ask, "question": "How strict should we be about SaaS experience?"}, {**ask, "id": "c2", "question": "What deal size matters?"}])
    assert [c["id"] for c in goal["role"]["structured"]["active_clarifications"]] == ["c2"]

@pytest.mark.parametrize("line, kept", [
    ("Salary range of 18 to 22 lakhs", False), ("Pay: £50k to £60k", False), ("Compensation of ₹30-40 LPA", False), ("CTC 18-22 LPA", False),
    ("Budget of 18 to 22 lakhs", True),  # may be the budget the person runs
    ("Has run salary benchmarking for 300 staff", True), ("Payroll for 3 countries", True), ("Pay-by-bank experience, 2+ years", True),
    ("Compensation planning for teams of 50", True),
])
def test_what_the_job_pays_is_not_asked_of_the_candidate(line, kept) -> None:
    assert not_the_pay([line]) == ([line] if kept else [])


async def test_the_first_draft_does_not_ask_for_the_salary() -> None:
    llm = _Writes(title="Data Analyst", about_role="Reporting.", responsibilities=["Report"], qualifications=["SQL at work", "Salary range of 18 to 22 lakhs"])
    assert (await generate_public_job(*_role(), [], llm)).qualifications == ["SQL at work"]
    # What the recruiter typed on the page themselves stays.
    mine = {"title": "Data Analyst", "about_role": "Reporting.", "responsibilities": ["Report"], "qualifications": ["SQL at work", "Salary: 18 lakhs"],
            "skills": [], "nice_to_have": [], "company_context": None, "why_this_role": None}
    llm = _Writes(**{**mine, "nice_to_have": ["Looker"], "changed_sections": ["nice_to_have", "qualifications"]})
    assert (await generate_public_job(*_role(), [], llm, messages=[], current=mine)).qualifications == mine["qualifications"]
