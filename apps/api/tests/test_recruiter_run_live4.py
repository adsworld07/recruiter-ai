"""Found in the fourth live run of the recruiter run (237 on)."""

import zoneinfo

import pytest

from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM, PublicJobDraftResult


@pytest.fixture
def server_zones_only():
    """The live server's own list has no old names (Debian 13 moved them to another package)."""
    zoneinfo.reset_tzpath(to=[])
    zoneinfo.ZoneInfo.clear_cache()
    yield
    zoneinfo.reset_tzpath()
    zoneinfo.ZoneInfo.clear_cache()


@pytest.mark.parametrize("name", ["Asia/Calcutta", "Asia/Kolkata", "Asia/Saigon", "Europe/Kiev", "US/Pacific", "Europe/London"])
def test_every_name_a_browser_gives_a_time_zone_is_known(server_zones_only, name) -> None:
    from recruiter_ai.domain.interviews import validate_timezone

    assert validate_timezone(name).key == name


def office(importance: str = "must_have") -> IdealCandidateCharacteristicLLM:
    return IdealCandidateCharacteristicLLM(name="London office attendance", description="Able to work 3 days a week in the London office.",
                                           importance=importance, source="explicit")


@pytest.mark.parametrize("words, is_a_must", [
    ("has to hit target. 3 days a week in the london office, thats a must. pounds", True),
    ("3 days in the office. That's a must", True),
    ("3 days in the office - must", True),
    ("3 days in the office is a must", True),
    ("based in London (essential)", True),
    ("London office 3 days, no exceptions", True),
    ("London office 3 days no exceptions", True),
    ("hybrid in London, this is non negotiable for them", True),
    # Said of something else, or taken back.
    ("3 days in the office, java is a must", False),
    ("java is a must, 3 days in the office", False),
    ("3 days in the office, must know java", False),
    ("3 days in the office, not a must", False),
    ("not in the office, thats a must", False),
    ("based in London. SaaS background, thats a must", False),
    ("3 days in the office, thats a must have for the client but not for me", False),
])
def test_a_must_said_after_the_place_is_heard(words, is_a_must) -> None:
    from recruiter_ai.intelligence.recruiter_words import only_what_was_asked

    assert [c.importance for c in only_what_was_asked([office()], words)] == ["must_have" if is_a_must else "preferred"]


@pytest.mark.parametrize("words, asked", [
    ("AE for a SaaS client, London. closing mid market deals. they sell HR software", False),
    ("AE, London. they sell HR software. must have sold HR software", True),
    ("AE, London. HR software background needed", True),
])
async def test_what_the_client_sells_is_not_asked_of_applicants_on_the_job_page(words, asked) -> None:
    from types import SimpleNamespace

    from tests.test_recruiter_run_brief import CURRENT
    from recruiter_ai.intelligence.generate_job import generate_public_job

    hr, deals = "Experience selling HR software", "Proven experience closing mid-market deals"
    written = PublicJobDraftResult(**{**CURRENT, "qualifications": [deals, hr], "nice_to_have": []})

    class Writer:
        async def complete_structured(self, **_):
            return SimpleNamespace(output=written)

    goal = SimpleNamespace(description_raw=words)
    role = SimpleNamespace(function_label="Sales", seniority=None, summary=None)
    out = await generate_public_job(goal, role, [], Writer(), [])
    assert (out.qualifications, out.nice_to_have) == (([deals, hr], []) if asked else ([deals], [hr]))

    # A line the recruiter put there themselves stays where they put it.
    kept = await generate_public_job(goal, role, [], Writer(), [SimpleNamespace(role="user", content="make it shorter")],
                                     current={**CURRENT, "qualifications": [deals, hr], "nice_to_have": []})
    assert hr in kept.qualifications


@pytest.mark.parametrize("line, said, reads", [
    ("Closing mid-market deals of 25k+ a year, hitting your targets", "deals 25k+ a year. pounds", "Closing mid-market deals of £25k+ a year, hitting your targets"),
    ("Close deals valued at 25k+ a year in pounds", "deals 25k+ a year. pounds", "Close deals valued at 25k+ a year in pounds"),
    ("Run a store with sales of 2m+ annually", "stores doing 2m+ a year. euros", "Run a store with sales of €2m+ annually"),
    ("Closing deals of £25k+ a year", "deals 25k+ a year. pounds", "Closing deals of £25k+ a year"),
    ("Contracts of 40k to 120k", "contracts 40k to 120k, gbp", "Contracts of £40k to £120k"),
    # Not money, or nobody can say which money it is.
    ("Grow revenue on a site with 5m users", "site has 5m users. pay in pounds", "Grow revenue on a site with 5m users"),
    ("Handle 10k requests a second", "10k requests a second, 80k gbp", "Handle 10k requests a second"),
    ("Closing deals of 25k+ a year", "deals 25k+ a year", "Closing deals of 25k+ a year"),
    ("Closing deals of 25k+ a year", "deals 25k+ a year, pounds or euros", "Closing deals of 25k+ a year"),
])
def test_money_on_the_job_page_carries_the_currency_i_named(line, said, reads) -> None:
    from recruiter_ai.intelligence.understand import money_with_currency

    assert money_with_currency(line, said) == reads


async def test_the_job_page_is_written_with_the_currency() -> None:
    from types import SimpleNamespace

    from tests.test_recruiter_run_brief import CURRENT
    from recruiter_ai.intelligence.generate_job import generate_public_job

    written = PublicJobDraftResult(**{**CURRENT, "about_role": "You close deals of 25k+ a year.", "why_this_role": None,
                                      "responsibilities": ["Close deals worth 25k+ a year"], "qualifications": ["Deals of 25k+ a year"],
                                      "nice_to_have": [], "changed_sections": ["about_role", "responsibilities", "qualifications"]})

    class Writer:
        async def complete_structured(self, **_):
            return SimpleNamespace(output=written)

    goal, role = SimpleNamespace(description_raw="AE, deals 25k+ a year"), SimpleNamespace(function_label="Sales", seniority=None, summary=None)
    out = await generate_public_job(goal, role, [], Writer(), [SimpleNamespace(role="user", content="pounds")], current=CURRENT)
    assert (out.about_role, out.responsibilities, out.qualifications) == (
        "You close deals of £25k+ a year.", ["Close deals worth £25k+ a year"], ["Deals of £25k+ a year"])


# ------------------------------------------------- an interviewer's feedback (243)


async def test_an_interviewers_feedback_is_news(client, session_factory) -> None:
    from datetime import UTC, datetime, timedelta
    from uuid import UUID, uuid4

    from tests.test_candidate_journey import seed
    from tests.test_twin_since import since
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.journey import InterviewFeedback

    s = await seed(client, session_factory, "fbnews")
    visit = datetime.now(UTC) - timedelta(minutes=5)

    async def feedback(source: str, at: datetime) -> None:
        async with session_factory() as ss:
            goal = await ss.get(HiringGoal, UUID(s["goal_id"]))
            ss.add(InterviewFeedback(
                id=uuid4(), organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]), hiring_goal_id=goal.id,
                status="submitted", interviewer_name="Dev Malhotra", interview_type="Interview", recommendation="recommend",
                author_user_id=goal.created_by, source=source, submitted_at=at))
            await ss.commit()

    # Written down by the team themselves, or before the visit: not news.
    await feedback("internal", datetime.now(UTC))
    await feedback("external_link", visit - timedelta(hours=1))
    assert (await since(client, visit))["total"] == 0
    await feedback("external_link", datetime.now(UTC))
    body = await since(client, visit, hiring_goal_id=s["goal_id"])
    assert body["counts"]["interviewer_feedback"] == 1 and body["total"] == 1
    assert body["interviewer_feedback"] == [
        {"interviewer": "Dev Malhotra", "application_id": s["app_id"], "candidate_name": "Asha Testcase"}]
