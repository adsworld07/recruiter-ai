"""Recruiter run, third live pass (24 Dec 2026): what went wrong with new resumes after the second release.

Every person here is made up for the test; none is from the recruiter run."""

from __future__ import annotations

from uuid import UUID

import pytest

from tests.test_people import resume, second_role, seed
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain import compensation
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.intelligence import work_history as wh

# ------------------------------------------------------------------ years asked in ordinary words


@pytest.mark.parametrize(("name", "description", "kind"), [
    ("Professional experience duration", "Has at least 3 years of professional experience as an Account Executive.", "Sales"),
    ("Experience length", "5+ years of backend development", "Software Engineering"),
    ("Professional tenure", "At least 5 years in sales", "Sales"),
    ("Experience level", "4+ years of data engineering", "Data Engineering"),
    ("Experience", "At least 5 years of professional software engineering experience", "Software Engineering"),
    ("5+ years of software development experience", None, "Software Engineering"),
    ("Experience", "Has at least 5 years of backend software development experience.", "Software Engineering"),
    ("Experience", "Candidate must have 4+ years of frontend work", "Software Engineering"),
    ("Experience", "Has 5+ years of Java", None),
    ("Contract length", "5 years of Python", None),  # years of one tool: dates can't show it
    ("Software", "5+ years of enterprise software procurement", None),
])
def test_years_asked_in_ordinary_words_are_added_up(name, description, kind) -> None:
    assert wh._what_kind(name, description) == kind


# ------------------------------------------------------------------ pay without a currency sign


@pytest.mark.parametrize(("line", "wanted"), [
    ("Looking for 72k base.", "72k"),
    ("Expecting 65-70k basic", "65-70k"),
    ("Would need a base of £110k.", "£110k"),
    ("Would want £80k", "£80k"),
])
def test_pay_said_the_way_people_say_it_is_read_and_kept_from_the_client(line: str, wanted: str) -> None:
    text = f"ASHA TESTCASE\nLeeds\n{line}\nNotice period: 30 days"
    assert compensation.from_resume(text)["expected_ctc"]["text"] == wanted
    assert wanted not in compensation.without_pay(text)


@pytest.mark.parametrize("line", ["Looking for 72k users", "Expecting 30k visitors at the base camp", "Would need a team of 5", "Grew it to a base of 110k customers"])
def test_other_things_counted_in_k_are_not_pay(line: str) -> None:
    assert compensation.from_resume(line) == {} and compensation.without_pay(line) == line


@pytest.mark.parametrize(("last_job", "state"), [
    ("Senior Engineer", "supported"),  # may well be the same work: the dates can't say it isn't, so what was read stands
    ("Warehouse Manager", "partially_supported"),
])
def test_a_title_that_names_no_field_never_takes_back_what_was_read(last_job: str, state: str) -> None:
    from datetime import date
    from types import SimpleNamespace

    text = f"EXPERIENCE\n{last_job}, Fernhill Games\nSep 2022 - Present\n- Work\nBackend Engineer, Oakmere Software\nJan 2018 - Dec 2021\n- APIs\n"
    req = SimpleNamespace(id=1, name="Experience", description="Has at least 5 years of backend development experience.")
    read = SimpleNamespace(requirement_id=1, state="supported", reason="Backend work at both companies.", unknowns=[])
    wh.apply_work_dates([req], [read], text, role_function="Software Engineering", today=date(2026, 12, 24))
    assert read.state == state
    assert (read.reason == "Backend work at both companies.") is (state == "supported")


# ------------------------------------------------------------------ "76 people you know may fit"


async def test_the_word_experience_is_no_sign_that_someone_fits(client, session_factory) -> None:
    s = await seed(client, session_factory, "live3-known")
    await resume(session_factory, s, s["app_id"], "Work experience: ran a bakery")
    gid, _ = await second_role(client, session_factory, title="Platform", name="Bo", email="bo@example.com")
    async with session_factory() as ss:
        for name in ("Experience", "PostgreSQL or MySQL"):
            ss.add(Requirement(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(gid), version=1, name=name, description=name,
                               importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed"))
        await ss.commit()
    assert (await client.get(f"/v1/hiring-goals/{gid}/known-people")).json() == {"count": 0}


# ------------------------------------------------------------------ "Nothing on the resume settles this", beside a line it read


@pytest.mark.parametrize("cited", [True, False])
async def test_a_line_the_twin_weighed_is_shown_when_it_settles_nothing(client, session_factory, cited) -> None:
    from sqlalchemy import select, update

    from tests.test_recruiter_run_judging import quoted, store_judgment
    from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment

    s = await seed(client, session_factory, f"live3-weighed-{cited}")
    await store_judgment(session_factory, s, "unknown")
    await quoted(session_factory, s, "I plan to stay in Leeds and want remote work")
    mine = CandidateEvidence.application_id == UUID(s["app_id"])
    async with session_factory() as ss:
        await ss.execute(update(CandidateEvidence).where(mine).values(state="unknown"))
        ids = list((await ss.execute(select(CandidateEvidence.id).where(mine))).scalars())
        await ss.execute(update(RequirementJudgment).where(RequirementJudgment.application_id == UUID(s["app_id"])).values(evidence_ids=ids if cited else []))
        await ss.commit()
    [r] = (await client.get(f"/v1/applications/{s['app_id']}/story")).json()["requirements"]
    assert r["verdict"] == "open"
    assert r["resume"] == (["I plan to stay in Leeds and want remote work"] if cited else [])
    assert r["note"] == ("I read this, and it doesn't settle it for me. Please decide from their words." if cited else None)


# ------------------------------------------------------------------ "Hi S," to S Balaji


@pytest.mark.parametrize(("name", "greeted"), [
    ("S Balaji", "S Balaji"), ("K. MEENA", "K. Meena"), ("A.P. Roy", "A.P. Roy"), ("J. Doe", "J. Doe"),
    ("S", "S"), ("AJ Kumar", "AJ"), ("Jo Lee", "Jo"), ("李 雷", "李"),
])
def test_an_initial_is_never_the_whole_greeting(name: str, greeted: str) -> None:
    assert cm.first_name(name) == greeted


# ------------------------------------------------------------------ a mail app folds a second email with the same subject onto the first

WHO = {"candidate_name": "Asha Rao", "role_title": "Backend Engineer", "organization": "Northline", "sender": "Rohan"}


def test_each_interview_has_emails_of_its_own() -> None:
    def subjects(kind: str, **moved) -> list[str]:
        return [cm.invitation_draft(**WHO, interview_type=kind, rescheduled=bool(moved), **moved)[0],
                *(s for s, _ in cm.followup_drafts(**WHO, interview_type=kind).values()),
                cm.cancellation_draft(**WHO, when=None, interview_type=kind)[0]]

    first, second = subjects("Introduction call"), subjects("Technical")
    assert not set(first) & set(second)
    assert first[0] == "Interview invitation: Backend Engineer at Northline (Introduction call)"
    moved = [subjects("Technical", instead_of=day)[0] for day in ("Mon 28 Dec", "Tue 29 Dec")]
    assert moved[0] == "New interview times: Backend Engineer at Northline (Technical, instead of Mon 28 Dec)" and len(set(moved)) == 2


# ------------------------------------------------------------------ the client's email is dated where the recruiter is


async def test_the_shortlist_email_carries_the_recruiters_own_date(client, session_factory, monkeypatch) -> None:
    from datetime import UTC, datetime

    from tests.test_role_review import advance
    from recruiter_ai.http.routes import role_reviews

    class Night(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 23, 22, 59, tzinfo=UTC).astimezone(tz)

    s = await seed(client, session_factory, "live3-date")
    await advance(client, s)
    monkeypatch.setattr(role_reviews, "datetime", Night)
    ask = {"name": "Mina", "email": "mina@example.com"}
    url = f"/v1/hiring-goals/{s['goal_id']}/reviews/preview"
    for zone, day in (("Asia/Kolkata", "24 Dec"), ("Europe/London", "23 Dec"), (None, "23 Dec")):
        assert (await client.post(url, json={**ask, "timezone": zone})).json()["email"]["subject"].endswith(day), zone
    assert (await client.post(url, json={**ask, "timezone": "Mars/Base"})).status_code == 422


# ------------------------------------------------------------------ a must-have added after they were read


async def read_earlier(client, session_factory, name: str) -> dict:
    """One person, read before the role's requirements changed."""
    from tests.test_stale_reevaluation import _bump_criteria, _link_run, _seed

    s = await _seed(client, session_factory, name)
    await _link_run(session_factory, s, version=1)
    await _bump_criteria(session_factory, s)
    return s


async def test_the_preview_says_who_was_read_before_the_role_changed(client, session_factory) -> None:
    from tests.test_role_review import advance

    s = await read_earlier(client, session_factory, "live3-outdated")
    await advance(client, s, str(s["app_id"]))
    ask = {"name": "Mina", "email": "mina@example.com"}
    out = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews/preview", json=ask)).json()
    assert out["read_before_change"] == [p["name"] for p in out["people"]] and len(out["people"]) == 1


# ------------------------------------------------------------------ "Read 14 again" counted people already turned down


@pytest.mark.parametrize("ended", ["reject", "withdrew"])
async def test_someone_whose_part_is_over_is_not_offered_to_be_read_again(client, session_factory, ended) -> None:
    s = await read_earlier(client, session_factory, f"live3-over-{ended}")
    url = f"/v1/hiring-goals/{s['goal_id']}/re-evaluation"
    assert (await client.get(url)).json()["stale_count"] == 1
    res = await client.post(f"/v1/applications/{s['app_id']}/decisions", json={"action": ended, "reason": "Not now"})
    assert res.status_code in (200, 201), res.text
    assert (await client.get(url)).json()["stale_count"] == 0


# ------------------------------------------------------------------ people search: only whoever had pasted every word in


async def test_a_few_words_also_find_whoever_has_nearly_all_of_them(client, session_factory) -> None:
    from tests.test_people import people

    s = await seed(client, session_factory, "live3-near")

    async def add(name: str, text: str) -> None:
        res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": name, "email": f"{name.lower()}@example.com"})
        await resume(session_factory, s, res.json()["application_id"], text)

    await resume(session_factory, s, s["app_id"], "Sold cars in Leeds. Skills: payroll software")
    await add("Bo", "Account Executive in Leeds, selling payroll software since 2019")
    await add("Cy", "Accountant in Leeds")
    out = await people(client, q="sold payroll software in Leeds")
    assert [(p["name"], p["near"]) for p in out["people"]] == [("Asha Testcase", False), ("Bo", True)]
    assert out["total"] == 2 and out["partial"] is False
    # Two words are a name or a skill, and asked for exactly.
    assert [p["name"] for p in (await people(client, q="sold cars"))["people"]] == ["Asha Testcase"]


# ------------------------------------------------------------------ an agency's role with no client told candidates the job was at the agency


async def test_a_role_without_a_client_is_noticed_where_other_roles_have_one(client, session_factory) -> None:
    s = await seed(client, session_factory, "live3-client")
    gid, _ = await second_role(client, session_factory, title="Platform")

    async def missing(goal_id: str) -> bool:
        return (await client.get(f"/v1/hiring-goals/{goal_id}")).json()["client_missing"]

    assert not await missing(gid)  # hiring for themselves, as far as anyone knows
    res = await client.put(f"/v1/hiring-goals/{s['goal_id']}/client", json={"name": "PayNest", "named": False})
    assert res.status_code == 200, res.text
    assert await missing(gid) and not await missing(s["goal_id"])
