"""Recruiter run (23 Dec 2026): what the client reads about a person on the shortlist."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from tests.test_candidate_journey import seed
from tests.test_candidate_story import quoted
from tests.test_interviewer_link import judged
from tests.test_role_review import advance, mail, share  # noqa: F401
from recruiter_ai.domain import client_words
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment, ResumeArtifact
from recruiter_ai.intelligence.work_history import SUM, UNCOUNTED


@pytest.mark.parametrize("quote, shown", [
    ("Ten years in logistics sales, returned in 2024 after caring for a parent", "Ten years in logistics sales"),
    ("Back at work after a planned career break", None),
    ("Took time out to raise two children. Led the payments migration", "Led the payments migration"),
    ("Returned from maternity leave in 2022; rebuilt the ledger service", "rebuilt the ledger service"),
    ("Recovering from surgery, open to remote work", "open to remote work"),
    ("Koregaon Park, Pune | [hidden]", "Koregaon Park, Pune"),
    ("[hidden] | [hidden]", None),
    ("Built billing, [hidden], in Python", "Built billing, in Python"),
    ("Lead developer, ten years, back from two years away", "Lead developer, ten years"),
    ("Kotlin claims service • Time away for a family member's care. Senior Developer, Harbourline", "Kotlin claims service. Senior Developer, Harbourline"),
    ("Returned after 18 months off; leads the ledger team", "leads the ledger team"),
    ("Left to look after my mother's health", None),
    ("Pune | [hidden] | [hidden]", "Pune"),
    ("Email | [hidden]", None),
    # Work that uses the same words stays whole.
    ("Moved 12 teams away from Oracle over two years", "Moved 12 teams away from Oracle over two years"),
    ("Built time off tracking for an HR product", "Built time off tracking for an HR product"),
    ("Sold to hospitals caring for 4,000 patients", "Sold to hospitals caring for 4,000 patients"),
    ("Built parental leave tracking for an HR product", "Built parental leave tracking for an HR product"),
    ("Launched the children's banking app", "Launched the children's banking app"),
])
def test_the_client_reads_about_the_work_only(quote, shown) -> None:
    assert client_words.for_client(quote) == shown


async def resume(session_factory, s, text: str) -> None:
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(s["app_id"]))
        ss.add(ResumeArtifact(id=uuid4(), organization_id=app.organization_id, candidate_id=app.candidate_id, application_id=app.id,
                              s3_key="k", content_sha256="2" * 64, file_name="r.pdf", mime_type="application/pdf", parse_status="success",
                              extracted_text=text))
        await ss.commit()


async def page(client, token) -> dict:
    return (await client.get(f"/v1/public/reviews/{token}")).json()["people"][0]


async def test_the_client_sees_the_job_they_do_now(client, session_factory, mail) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rrc1")
    await judged(session_factory, s, "supported")
    await resume(session_factory, s, "ASHA TESTCASE\n\nEXPERIENCE\nSenior Backend Engineer, Tallywise (Mar 2021 - Present)\nBuilt billing\n"
                                     "Backend Engineer, Northbeam (Jan 2018 - Feb 2021)\nBuilt search\n")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    assert (await page(client, token))["now"] == "Senior Backend Engineer, Tallywise (Mar 2021 - Present)"


async def test_partly_shown_with_nothing_to_show_is_still_open(client, session_factory, mail) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rrc2")
    await judged(session_factory, s, "partially_supported")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    [r] = (await page(client, token))["requirements"]
    assert r["verdict"] == "open" and r["quotes"] == []


async def test_a_family_reason_never_reaches_the_client(client, session_factory, mail) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rrc3")
    await judged(session_factory, s, "supported")
    await quoted(session_factory, s, "Ten years of Python, back since 2024 after caring for a parent")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    seen = await page(client, token)
    assert "parent" not in str(seen) and seen["requirements"][0]["quotes"] == ["Ten years of Python"]


async def test_the_client_is_greeted_by_first_name_and_sees_mentioned_pay(client, session_factory, mail) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rrc4")
    await judged(session_factory, s, "supported")
    async with session_factory() as ss:
        from recruiter_ai.domain import compensation
        from recruiter_ai.domain.models.candidate import Candidate
        app = await ss.get(CandidateApplication, UUID(s["app_id"]))
        compensation.note_from_resume(await ss.get(Candidate, app.candidate_id), "ASHA\nBase £52k, OTE £104k. One month's notice.\n")
        await ss.commit()
    await advance(client, s)
    token, _ = await share(client, s, mail, name="Ruth Adeyemi", show_pay=True)
    assert "\n\nHi Ruth,\n\n" in mail.send_email.await_args.kwargs["text"]
    seen = await page(client, token)
    assert seen["pay"]["mentioned"] == "Base £52k, OTE £104k" and seen["pay"]["notice_period"] == "One month"


async def test_the_twins_caution_about_job_titles_is_not_told_to_the_client(client, session_factory, mail) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rrc9")
    await judged(session_factory, s, "supported")
    async with session_factory() as ss:
        [j] = (await ss.execute(select(RequirementJudgment).where(RequirementJudgment.application_id == UUID(s["app_id"])))).scalars()
        j.reason = f"{SUM} 6 years{UNCOUNTED} (Staff Engineer) don't say it was software engineering work. You asked for 5 or more."
        await ss.commit()
    await quoted(session_factory, s, "Led the Java payment platform")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    [r] = (await page(client, token))["requirements"]
    assert r["verdict"] == "shown" and r["note"] is None and r["quotes"] == ["Led the Java payment platform"]


async def test_the_client_is_not_shown_dates_alone_or_what_the_sum_left_out(client, session_factory, mail) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rrc10")
    await judged(session_factory, s, "supported")
    async with session_factory() as ss:
        [j] = (await ss.execute(select(RequirementJudgment).where(RequirementJudgment.application_id == UUID(s["app_id"])))).scalars()
        j.reason = (f"{SUM} 5 years 4 months: Aug 2023 to now (3 years 5 months), Sep 2021 to Jul 2023 (1 year 11 months). Not counted: "
                    "Jul 2019 to Aug 2021 (2 years 2 months) as Associate Engineer, because the title doesn't say it was software engineering work. You asked for 5 or more.")
        await ss.commit()
    await quoted(session_factory, s, "Aug 2023 - Present")
    await quoted(session_factory, s, "Loan platform in Python, since 2023")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    [r] = (await page(client, token))["requirements"]
    assert r["note"] == f"{SUM} 5 years 4 months: Aug 2023 to now (3 years 5 months), Sep 2021 to Jul 2023 (1 year 11 months). You asked for 5 or more."
    assert r["quotes"] == ["Loan platform in Python, since 2023"]


async def test_an_answer_about_something_else_does_not_stand_as_the_proof(client, session_factory, mail) -> None:  # noqa: F811
    """An answer about Redis was the first line under "PostgreSQL: Shown"."""
    s = await seed(client, session_factory, "rrc11")
    await judged(session_factory, s, "supported")
    await quoted(session_factory, s, "Built billing in Python")
    await quoted(session_factory, s, "I used Redis queues day to day", source="screening")
    async with session_factory() as ss:
        await ss.execute(update(CandidateEvidence).where(CandidateEvidence.source_type == "screening").values(state="unknown"))
        await ss.commit()
    await advance(client, s)
    token, _ = await share(client, s, mail)
    [r] = (await page(client, token))["requirements"]
    assert r["verdict"] == "shown" and r["quotes"] == ["Built billing in Python"]


async def test_an_answer_that_settled_nothing_is_still_shown_while_the_question_is_open(client, session_factory) -> None:
    s = await seed(client, session_factory, "rrc12")
    await judged(session_factory, s, "unknown")
    await quoted(session_factory, s, "I would need to check", source="screening")
    async with session_factory() as ss:
        await ss.execute(update(CandidateEvidence).where(CandidateEvidence.source_type == "screening").values(state="unknown"))
        await ss.commit()
    [r] = (await client.get(f"/v1/applications/{s['app_id']}/story")).json()["requirements"]
    assert r["verdict"] == "open" and r["answers"] == ["I would need to check"]


def test_the_job_they_do_now_names_the_employer_on_the_line_above_the_dates() -> None:
    text = "ASHA TESTCASE\n\nEXPERIENCE\nSenior Backend Engineer, Tallywise, Pune\nMar 2021 - Present\nBuilt billing\n"
    assert client_words.job_now(text) == "Senior Backend Engineer, Tallywise, Pune, Mar 2021 - Present"


async def test_one_line_is_shown_once_after_the_contact_details_are_taken_out(client, session_factory, mail) -> None:  # noqa: F811
    s = await seed(client, session_factory, "rrc13")
    await judged(session_factory, s, "supported")
    await quoted(session_factory, s, "Baner, Pune | asha@example.com")
    await quoted(session_factory, s, "Baner, Pune")
    await quoted(session_factory, s, "Baner, Pune.")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    assert (await page(client, token))["requirements"][0]["quotes"] == ["Baner, Pune"]


@pytest.mark.parametrize("quote, shown", [
    ("New business only: £38k to £85k contracts.• 112% of target in 2025.", "New business only: £38k to £85k contracts. · 112% of target in 2025."),
    ("• Ran the depot\n• Cut delays by a third", "Ran the depot · Cut delays by a third"),
    ("Ran the depot • Career break to raise my children • Cut delays", "Ran the depot · Cut delays"),
])
def test_two_bullets_in_one_quote_do_not_run_together(quote, shown) -> None:
    assert client_words.for_client(quote) == shown
