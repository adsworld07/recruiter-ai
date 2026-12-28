"""Recruiter run (23 Dec 2026): pay and notice written the way people write them
("Expected 38 LPA", "One month's notice") showed as "not stated", to the recruiter
and to the client."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from tests.test_candidate_journey import seed
from recruiter_ai.domain import compensation as pay
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact


def said(line: str) -> dict[str, str]:
    text = f"MEERA IYER\nPune | meera@example.com\n{line}\nBuilt payment services"
    found = pay.from_resume(text)
    for f in found.values():
        assert text[f["start"]:f["start"] + len(f["quote"])] == f["quote"]
    return {k: f["text"] for k, f in found.items()}


@pytest.mark.parametrize("line, expected", [
    ("Expected 42 LPA", {"expected_ctc": "42 LPA"}),
    ("Current 21.5 LPA, expected 28-30 LPA.", {"current_ctc": "21.5 LPA", "expected_ctc": "28-30 LPA"}),
    ("Expected: ₹35 lakhs p.a.", {"expected_ctc": "₹35 lakhs p.a."}),
    ("Expecting £55k.", {"expected_ctc": "£55k"}),
    ("Looking for a package of €90,000", {"expected_ctc": "€90,000"}),
    ("Seeking £48k base, open on bonus", {"expected_ctc": "£48k"}),
    ("I'm looking for a salary of around $140k", {"expected_ctc": "$140k"}),
    ("Current base £85k; I'd need £92k.", {"current_ctc": "£85k", "expected_ctc": "£92k"}),
    ("Currently on a base of €64,000", {"current_ctc": "€64,000"}),
    ("I would want ₹32 lakhs.", {"expected_ctc": "₹32 lakhs"}),
    ("I need at least $120k base", {"expected_ctc": "$120k"}),
    ("Two months' notice.", {"notice_period": "Two months"}),
    ("3 weeks notice", {"notice_period": "3 weeks"}),
    ("On one month\u2019s notice", {"notice_period": "one month"}),
    ("Can join within 45 days", {"notice_period": "45 days"}),
    ("Available in 6 weeks", {"notice_period": "6 weeks"}),
])
def test_it_is_read_however_it_is_written(line, expected) -> None:
    assert said(line) == expected


@pytest.mark.parametrize("line", [
    "Expected 38 people at the launch", "Looking for £2 million in seed funding", "Current £30k contract book",
    "Seeking a role in a 50 person team", "Expected £120k ARR from the pilot", "Reports are available within 3 days",
    "Gave customers 30 days notice of price changes", "Built the notice board", "Average deal £45k",
    "They would need £90k of stock", "I needed £50k to open the site", "Current base of £2m accounts", "Services can start in 2 days instead of 9", "Moved the current 40 lakh records to Postgres",
])
def test_work_is_not_read_as_pay_or_notice(line) -> None:
    assert said(line) == {} and pay.mentioned(line) is None


@pytest.mark.parametrize("line, words", [
    ("Base £52k, OTE £104k.", "Base £52k, OTE £104k"), ("CTC: 19 LPA", "CTC: 19 LPA"), ("Salary: £85,000", "Salary: £85,000"),
    ("Package €70,000 plus car", "Package €70,000"),
])
def test_pay_that_does_not_say_which_is_shown_as_written_and_not_sorted(line, words) -> None:
    assert said(line) == {}
    assert pay.mentioned(f"MEERA\n{line}\nx")["quote"] == words


def test_notice_in_words_can_be_compared() -> None:
    assert pay.days("One month") == 30 and pay.days("Two weeks") == 14 and pay.days("three months") == 90


@pytest.mark.parametrize("line", ["Base £52k, OTE £104k", "Expected 42 LPA", "Looking for £62k base", "Current base £85k; I'd need £92k", "One month's notice", "Can join within 45 days"])
def test_a_client_who_was_not_given_pay_never_reads_it_in_a_quote(line) -> None:
    hidden = pay.without_pay(f"Sold HR software. {line}. Closed 40 deals.")
    assert not any(ch in hidden for ch in "£") and "LPA" not in hidden and "month" not in hidden and "45" not in hidden
    assert "Sold HR software" in hidden and "Closed 40 deals" in hidden


async def test_people_already_read_are_looked_at_again(client, session_factory) -> None:
    s = await seed(client, session_factory, "rrp1")
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(s["app_id"]))
        from recruiter_ai.domain.models.candidate import Candidate
        cand = await ss.get(Candidate, app.candidate_id)
        cand.pay = {"resume_read": True}
        ss.add(ResumeArtifact(id=uuid4(), organization_id=app.organization_id, candidate_id=app.candidate_id, application_id=app.id,
                              s3_key="k", content_sha256="1" * 64, file_name="r.pdf", mime_type="application/pdf", parse_status="success",
                              extracted_text="ASHA\nBase £52k, OTE £104k. One month's notice.\n"))
        await ss.commit()
    assert await pay.read_older_resumes(session_factory) == 1
    got = (await client.get(f"/v1/applications/{s['app_id']}")).json()["pay"]
    assert got["notice_period"]["text"] == "One month" and got["current_ctc"] is None
    assert got["mentioned"]["text"] == "Base £52k, OTE £104k"
    # The file a person is given about themselves holds what is known, not our own bookkeeping.
    file = (await client.get(f"/v1/candidates/{cand.id}/export")).json()
    assert file["candidate"]["pay_and_notice_period"].keys() == {"notice_period", "mentioned"}
    # Once the recruiter says which it is, the loose words are no longer needed.
    after = (await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "£52k base"})).json()
    assert after["mentioned"] is None


def _pool(*resumes: str):
    from types import SimpleNamespace

    from recruiter_ai.twin.search_room import journey
    people = []
    for text in resumes:
        person = SimpleNamespace(pay={})
        pay.note_from_resume(person, text)
        people.append((SimpleNamespace(id=uuid4()), person))
    names = {a.id: n for (a, _), n in zip(people, ("Mina", "Omar"), strict=False)}
    return lambda asked, focused=False: "\n".join(b.content for b in journey._pay_answer(asked, people, names, focused))


def test_the_twin_says_what_a_resume_says_about_pay() -> None:
    ask = _pool("MINA\nBase £52k, OTE £104k. One month's notice.\n", "OMAR\nBuilt things\n")
    said = ask("What are their salary expectations?")
    assert "Mina: the resume says “Base £52k, OTE £104k”, without saying if it is current or expected" in said
    assert "Omar: expected pay not stated" in said
    # Never counted in or out of a budget on a figure that might be what they earn now.
    within = _pool("MINA\nCTC: 19 LPA\n")("Who is within 25 LPA?")
    assert "no one on record" in within and "CTC: 19 LPA" in within
