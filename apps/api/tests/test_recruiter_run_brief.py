"""Recruiter run (23 Dec 2026): from a messy brief to a job page.

The Twin said it had updated the requirements and the draft hadn't moved; "3
days in office" stayed on-site; "pay is pounds" never reached the pay; "client
wants someone fast" became a requirement about working at speed; and a drafted
job description arrived with no responsibilities or requirements at all.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.intelligence.generate_job import generate_public_job, keep_recruiter_text
from recruiter_ai.intelligence.recruiter_words import only_what_was_asked, with_alternatives
from recruiter_ai.intelligence.understand import facts_said_in, job_facts, understand_hiring_goal
from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM, PublicJobDraftResult, UnderstandResult

CURRENT = {
    "title": "Senior Backend Engineer", "about_role": "You build payment services.", "why_this_role": "Own payments.",
    "company_context": None, "responsibilities": ["Build payment services"], "qualifications": ["Strong Java skills"],
    "skills": ["Java"], "nice_to_have": [],
}


def draft(**kw) -> PublicJobDraftResult:
    return PublicJobDraftResult(**{**CURRENT, **kw})


def read(**kw) -> UnderstandResult:
    return UnderstandResult(**{**dict(
        title="Account Executive", function_label="Sales", function_confidence="known", seniority=None, location="London",
        summary="Sells software.", requirements=[]), **kw})


# ------------------------------------------ what was asked reaches the draft (1)


def test_a_section_that_now_says_what_was_asked_is_kept_even_when_it_was_not_declared() -> None:
    new = draft(qualifications=["Strong Java, Kotlin or Go skills"], about_role="You shape our payment platform.", changed_sections=[])
    out = keep_recruiter_text(new, CURRENT, asked="java, kotlin or go is fine")
    assert out.qualifications == ["Strong Java, Kotlin or Go skills"]
    assert out.about_role == CURRENT["about_role"]  # reworded without being asked: theirs stands
    assert out.changed_sections == ["qualifications"]


def test_the_question_i_asked_is_not_taken_for_their_answer() -> None:
    new = draft(about_role="You build payment services in your primary language.", changed_sections=[])
    asked = "\n[Structured Answers Provided]:\nDecision on 'Which primary language?': Java"
    assert keep_recruiter_text(new, CURRENT, asked=asked).changed_sections == []


# ---------------------------------------------- place, days and pay (4, 12)


@pytest.mark.parametrize("words", ["3 days in office", "in office 3 days a week", "2-3 days a week from the office", "three days onsite"])
def test_some_days_in_the_office_is_hybrid(words) -> None:
    assert job_facts(read(work_mode="onsite"), words)["work_mode"] == "hybrid"
    assert job_facts(read(work_mode=None), words)["work_mode"] == "hybrid"


def test_five_days_in_the_office_is_not_hybrid() -> None:
    assert job_facts(read(work_mode="onsite"), "5 days in office")["work_mode"] == "onsite"


def test_the_currency_said_later_reaches_the_pay() -> None:
    assert job_facts(read(pay="60-75k"), "base 60-75k\npay is pounds")["pay"] == "£60-75k"
    assert job_facts(read(pay="£60-75k"), "base £60-75k")["pay"] == "£60-75k"
    assert job_facts(read(pay="60-75k"), "60-75k, pounds or euros")["pay"] == "60-75k"  # two named: not guessed
    assert job_facts(read(pay="30-40 lakhs"), "30-40 lakhs")["pay"] == "30-40 lakhs"


def test_only_what_the_newest_message_speaks_to_may_replace_a_filled_in_field() -> None:
    assert facts_said_in("pay is pounds", "London") == ["pay"]
    assert facts_said_in("3 days in office", "Bengaluru") == ["work_mode"]
    assert facts_said_in("make it a 6 month contract in London", "London") == ["location", "employment_type"]
    assert facts_said_in("must have closed deals of 50k", "London") == []
    assert facts_said_in("java, kotlin or go", "Bengaluru") == []


# --------------------------------------------------- urgency is about the hire (3)


def test_needing_someone_fast_is_never_a_requirement() -> None:
    said = "Senior backend engineer, java. client wants someone fast"
    asked = [
        IdealCandidateCharacteristicLLM(name="Fast delivery", description="Delivers work rapidly under pressure.", importance="must_have",
                                        why_it_matters="", source="explicit", recruiter_quote="client wants someone fast"),
        IdealCandidateCharacteristicLLM(name="Java", description="Has built services in Java.", importance="must_have",
                                        why_it_matters="", source="explicit", recruiter_quote="java"),
    ]
    assert [c.name for c in only_what_was_asked(asked, said)] == ["Java"]


def test_speed_the_recruiter_asked_for_in_the_person_stays() -> None:
    c = IdealCandidateCharacteristicLLM(name="Fast learner", description="Picks up new tools quickly.", importance="must_have",
                                        why_it_matters="", source="explicit", recruiter_quote="must be a fast learner")
    assert only_what_was_asked([c], "must be a fast learner") == [c]


# ------------------------------------------------------ "or" stays an "or" (7)


def test_alternatives_stay_together_on_the_job_page() -> None:
    assert with_alternatives(["Java", "Kotlin", "Go", "PostgreSQL", "MySQL"], "java, kotlin or go. postgres or MySQL") == [
        "Java, Kotlin or Go", "PostgreSQL or MySQL"]
    assert with_alternatives(["PostgreSQL", "Kafka", "MySQL"], "PostgreSQL/MySQL and Kafka") == ["PostgreSQL or MySQL", "Kafka"]
    assert with_alternatives(["Java", "Go"], "Java and Go") == ["Java", "Go"]
    assert with_alternatives(["Java"], "java, kotlin or go") == ["Java"]


# ------------------------------------------------- a draft is a whole draft (11)


class Writer:
    """Returns each draft in turn, and remembers what it was asked."""

    def __init__(self, *drafts: PublicJobDraftResult) -> None:
        self.drafts, self.asked = list(drafts), []

    async def complete_structured(self, *, task, response_model, messages):
        self.asked.append("\n".join(m.text for m in messages))
        return SimpleNamespace(output=self.drafts.pop(0))


def role_and_goal():
    org, goal_id = uuid4(), uuid4()
    goal = HiringGoal(id=goal_id, organization_id=org, title="Account Executive", description_raw="AE for saas client, london, hunter")
    role = Role(id=uuid4(), hiring_goal_id=goal_id, function_label="Sales", seniority=None, summary="Sells software.")

    def need(name: str, description: str, importance: str) -> Requirement:
        return Requirement(id=uuid4(), stable_id=uuid4(), organization_id=org, hiring_goal_id=goal_id, version=1, name=name,
                           description=description, importance=importance, type="skill", source="twin_extracted", confirmation_state="proposed")

    return goal, role, [need("New business sales", "Has won new business", "must_have"), need("SaaS", "Has sold SaaS", "preferred")]


async def test_a_draft_with_nothing_in_it_is_written_again() -> None:
    goal, role, reqs = role_and_goal()
    empty = draft(title="Account Executive", responsibilities=[], qualifications=[], skills=[])
    whole = draft(title="Account Executive", responsibilities=["Win new customers"], qualifications=["You have won new business"])
    llm = Writer(empty, whole)
    out = await generate_public_job(goal, role, reqs, llm)
    assert out.responsibilities == ["Win new customers"] and out.qualifications == ["You have won new business"]
    assert len(llm.asked) == 2


async def test_requirements_come_from_what_was_asked_when_the_writer_leaves_them_out_twice() -> None:
    goal, role, reqs = role_and_goal()
    empty = draft(title="Account Executive", responsibilities=["Win new customers"], qualifications=[], nice_to_have=[], skills=[])
    out = await generate_public_job(goal, role, reqs, Writer(empty, empty))
    assert out.qualifications == ["Has won new business"] and out.nice_to_have == ["Has sold SaaS"]


async def test_a_line_about_a_fast_paced_place_nobody_described_is_left_out() -> None:
    goal, role, reqs = role_and_goal()
    out = await generate_public_job(goal, role, reqs, Writer(draft(
        responsibilities=["Win new customers", "Deliver work rapidly in a fast-paced environment"],
        qualifications=["You have won new business", "Thrives in a fast-paced team"])))
    assert out.responsibilities == ["Win new customers"] and out.qualifications == ["You have won new business"]


async def test_a_line_they_typed_themselves_survives_a_revision() -> None:
    goal, role, reqs = role_and_goal()
    mine = {**CURRENT, "responsibilities": ["Ship in a fast-paced team"]}
    out = await generate_public_job(goal, role, reqs, Writer(draft(
        responsibilities=["Ship in a fast-paced team", "Mentor two juniors"], changed_sections=["responsibilities"])), current=mine)
    assert out.responsibilities == ["Ship in a fast-paced team", "Mentor two juniors"]


async def test_the_currency_the_twin_asked_about_is_not_the_one_they_chose() -> None:
    goal, role, _ = role_and_goal()
    chat = ["User: AE, london, 60-75k", "Assistant: Is that in pounds or dollars?",
            "User: \n[Structured Answers Provided]:\nDecision on 'Is the pay in pounds or dollars?': Pounds"]
    reader = SimpleNamespace(complete_structured=None)

    async def complete_structured(**_kw):
        return SimpleNamespace(output=read(pay="60-75k"))

    reader.complete_structured = complete_structured
    role, _reqs = await understand_hiring_goal(goal, role, chat, reader, latest=chat[-1])
    assert role.structured["job_facts"]["pay"] == "£60-75k"
    assert role.structured["job_facts_said_now"] == ["pay"]


# ------------------------------- found in the rerun: what applicants must have is on the page


def _msg(role: str, content: str) -> SimpleNamespace:
    return SimpleNamespace(role=role, content=content)


async def test_the_years_they_gave_are_on_the_page() -> None:
    goal, role, reqs = role_and_goal()
    goal.description_raw = "AE for saas client, 3 yrs+ closing"
    reqs[0].description = "Has at least 3 years closing new business"
    without = draft(responsibilities=["Win new customers"], qualifications=["You have won new business"])
    said_it = draft(responsibilities=["Win new customers"], qualifications=["3+ years winning new business"])
    llm = Writer(without, said_it)
    assert (await generate_public_job(goal, role, reqs, llm)).qualifications == ["3+ years winning new business"]
    assert "3" in llm.asked[1].split("left out")[1]
    # Forgotten twice: the requirement says it itself.
    out = await generate_public_job(goal, role, reqs, Writer(without, without))
    assert out.qualifications == ["Has at least 3 years closing new business", "You have won new business"]


async def test_years_already_there_or_never_given_ask_for_nothing_more() -> None:
    goal, role, reqs = role_and_goal()
    whole = draft(responsibilities=["Win new customers"], qualifications=["You have won new business"])
    llm = Writer(whole)
    await generate_public_job(goal, role, reqs, llm)
    goal.description_raw = "AE, 3 yrs+"
    llm2 = Writer(draft(responsibilities=["Win"], qualifications=["At least 3 years in sales"]))
    await generate_public_job(goal, role, reqs, llm2)
    assert (len(llm.asked), len(llm2.asked)) == (1, 1)


async def test_a_revision_that_forgot_what_was_asked_is_asked_again() -> None:
    goal, role, reqs = role_and_goal()
    same = draft(**{k: v for k, v in CURRENT.items()}, changed_sections=[])
    better = draft(**{**CURRENT, "qualifications": [*CURRENT["qualifications"], "Knows Postgres or MySQL"]}, changed_sections=["qualifications"])
    llm = Writer(same, better)
    out = await generate_public_job(goal, role, reqs, llm, [_msg("user", "they must know postgres or mysql")], current=dict(CURRENT))
    assert out.changed_sections == ["qualifications"] and "Knows Postgres or MySQL" in out.qualifications


async def test_a_thank_you_changes_nothing_and_asks_nothing_more() -> None:
    goal, role, reqs = role_and_goal()
    llm = Writer(draft(**CURRENT, changed_sections=[]))
    out = await generate_public_job(goal, role, reqs, llm, [_msg("user", "ok thanks, looks good")], current=dict(CURRENT))
    assert out.changed_sections == [] and len(llm.asked) == 1


# --------------------------------- what they insisted on, in the local rerun (170, 171)

AE_BRIEF = "AE in London, 60-75k base plus commission, 3 days in the office"
AE_MORE = "deals should be 25k a year or bigger. must be able to get to the London office 3 days. pay is pounds"


def wanted(name, description="", type="constraint", importance="must_have"):
    return SimpleNamespace(name=name, description=description, type=type, importance=importance)


def test_a_place_the_recruiter_insisted_on_is_never_dropped_from_the_must_haves() -> None:
    from recruiter_ai.intelligence.recruiter_words import with_insisted_place

    deals = IdealCandidateCharacteristicLLM(name="Deal closing", description="Closes deals", importance="must_have", source="explicit")
    understood = [wanted("Deal size", "25k or more", type="experience"),
                  wanted("Ability to commute to London office", "Can get to the London office 3 days a week")]
    out = with_insisted_place([deals], f"{AE_BRIEF}\n{AE_MORE}", understood)
    assert [(c.name, c.description, c.importance) for c in out] == [
        ("Deal closing", "Closes deals", "must_have"),
        ("Ability to commute to London office", "Can get to the London office 3 days a week", "must_have")]
    assert with_insisted_place(out, AE_MORE, understood) == out  # there already: not added twice
    assert with_insisted_place([deals], AE_BRIEF, understood) == [deals]  # said, not insisted on: it describes the job
    for no in ("They don't have to be based in London.", "Nobody needs to come to the office", "must not be fully office based"):
        assert with_insisted_place([deals], no, understood) == [deals]
    assert with_insisted_place([deals], AE_MORE, understood[:1]) == [deals]  # nothing understood to add


async def test_the_must_haves_drafted_for_a_role_keep_the_office(client, session_factory, auth_headers, monkeypatch) -> None:
    from tests.test_candidate_journey import seed
    from recruiter_ai.domain.models.hiring import HiringGoal, HiringGoalMessage, Requirement
    from recruiter_ai.intelligence import generate_job
    from recruiter_ai.llm.schemas import IdealCandidateDraftResult

    s = await seed(client, session_factory, "brief170")
    async with session_factory() as ss:
        goal = await ss.get(HiringGoal, UUID(s["goal_id"]))
        goal.description_raw = AE_BRIEF
        ss.add(HiringGoalMessage(id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id, role="user", content=AE_MORE))
        ss.add(Requirement(id=uuid4(), stable_id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id,
                           version=goal.requirements_version, name="Can get to the London office", description="3 days a week",
                           importance="must_have", type="constraint", source="twin_extracted", confirmation_state="proposed"))
        await ss.commit()

    async def synthesize(*_a, **_k):
        return IdealCandidateDraftResult(narrative="n", characteristics=[
            IdealCandidateCharacteristicLLM(name="Deal closing", description="Closes deals", importance="must_have", source="explicit")])

    monkeypatch.setattr(generate_job, "synthesize_ideal_candidate", synthesize)
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/ideal-candidate/draft")
    assert res.status_code == 200, res.text
    assert [c["name"] for c in res.json()["characteristics"]] == ["Deal closing", "Can get to the London office"]


def test_pay_the_reader_writes_out_in_full_is_the_pay_they_gave() -> None:
    said = f"{AE_BRIEF}\n{AE_MORE}"
    assert job_facts(read(pay="60,000-75,000 base plus commission"), said)["pay"] == "£60,000-75,000 base plus commission"
    assert "pay" not in job_facts(read(pay="65,000-75,000"), said)  # a figure nobody gave
    assert "pay" not in job_facts(read(pay="60,000"), "team of 60")  # only a "k" is a thousand


def test_pay_already_understood_gets_its_currency_when_the_reader_leaves_pay_out() -> None:
    said = f"{AE_BRIEF}\n{AE_MORE}"
    assert job_facts(read(pay=None), said, before={"pay": "60-75k base plus commission"})["pay"] == "£60-75k base plus commission"
    assert "pay" not in job_facts(read(pay=None), "no numbers yet", before={"pay": "60-75k"})  # what they said has changed
