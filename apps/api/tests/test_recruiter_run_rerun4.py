"""Found in the last local rerun of the recruiter run (229 on)."""

import pytest

from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM


def place(importance: str = "must_have") -> IdealCandidateCharacteristicLLM:
    return IdealCandidateCharacteristicLLM(
        name="Location or relocation", description="Currently based in Bengaluru or ready to move there.",
        importance=importance, source="explicit")


@pytest.mark.parametrize("brief", [
    "sr backend person, java or go. 3 days office. must be in blr or ready to move",
    "Backend engineer. They need to be in Bengaluru.",
    "Has to be near Pune, or able to move",
    "must be willing to move to Pune",
])
def test_must_be_in_a_city_is_a_must_have(brief) -> None:
    from recruiter_ai.intelligence.recruiter_words import only_what_was_asked

    assert [c.importance for c in only_what_was_asked([place()], brief)] == ["must_have"]


@pytest.mark.parametrize("brief", [
    "sr backend person in blr, java or go. 3 days office",
    "must be good with postgres. role is in Bengaluru, hybrid",
    "must have moved fast in a startup. Bengaluru",
])
def test_a_place_only_mentioned_still_describes_the_job(brief) -> None:
    from recruiter_ai.intelligence.recruiter_words import only_what_was_asked

    assert [c.importance for c in only_what_was_asked([place()], brief)] == ["preferred"]


@pytest.mark.parametrize("asks, said", [
    ([], "That's enough for me to write the job description. Read it through"),
    ([{"id": "q1", "question": "Is Python a deal-breaker?", "reason": "r", "input_type": "single_select",
       "options": [{"id": "y", "label": "Yes"}]}],
     "I'll start writing the job description now. Your answer to the question below goes into it. Then read it through"),
])
async def test_a_question_still_open_is_not_called_enough(app, client, settings, asks, said) -> None:
    import json

    from tests import test_role_function_required as t
    from tests.conftest import register_user
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway

    class Asks(t.FlakyProvider):
        async def complete_json(self, *, schema_name, **kw) -> str:
            if schema_name == "UnderstandResult":
                return json.dumps(t.ROLE_READ)
            return json.dumps({"response": "Just one detail on the stack.", "is_ready_to_draft": True, "clarifications": asks})

    gateway = build_gateway(settings, {"gemini": Asks(0)})
    app.dependency_overrides[get_llm] = lambda: gateway
    await register_user(client, email="rerun4@example.com", organization_name="Rerun")
    goal_id = await t._new_goal(client)
    res = await client.post(f"/v1/hiring-goals/{goal_id}/chat", json={"content": "Java or Go"})
    assert res.status_code == 200 and res.json()["status"] == "job_drafted", res.text
    replies = (await client.get(f"/v1/hiring-goals/{goal_id}/messages")).json()
    last = [m["content"] for m in replies if m["role"] == "assistant"][-1]
    assert said in last and ("enough for me" in last) == (not asks)


def answered(question: str, answer: str) -> str:
    return f"AE in London, hybrid\n[Structured Answers Provided]:\nDecision on '{question}': {answer}"


OFFICE = "How strictly enforced is the 3-day in-office requirement?"
MUST_THEY = "Must they be based in London?"


@pytest.mark.parametrize("words, is_a_must", [
    (answered(OFFICE, "Hard rule (3 days fixed in London office)"), True),
    (answered(OFFICE, "Strict requirement"), True),
    (answered(OFFICE, "Non-negotiable"), True),
    (answered(MUST_THEY, "Yes"), True),
    (answered(MUST_THEY, "Required, or able to move"), True),
    ("AE in London. 3 days in the office is mandatory", True),
    ("must be based in London, no exceptions", True),
    # The Twin's question is not the recruiter's word, whichever way they answered it.
    (answered(OFFICE, "Flexible hybrid schedule"), False),
    (answered(MUST_THEY, "No, remote is fine"), False),
    (answered(MUST_THEY, "Preferred, but not required"), False),
    (answered("How important is hitting target?", "Strict requirement"), False),
    ("AE in London, office is not mandatory", False),
])
def test_an_answer_about_place_is_heard(words, is_a_must) -> None:
    from types import SimpleNamespace

    from recruiter_ai.intelligence.recruiter_words import only_what_was_asked, with_insisted_place

    deals = IdealCandidateCharacteristicLLM(name="Deal closing", description="Closes deals", importance="must_have", source="explicit")
    understood = [SimpleNamespace(name="Hybrid work policy", description="Can work 3 days a week in the London office",
                                  type="constraint", importance="must_have")]
    names = [c.name for c in with_insisted_place([deals], words, understood)]
    assert ("Hybrid work policy" in names) == is_a_must
    assert [c.importance for c in only_what_was_asked([place()], words)] == ["must_have" if is_a_must else "preferred"]


@pytest.mark.parametrize("name, description", [
    ("Local proximity to site", "Lives within 30 minutes of the site."),
    ("Easy commute", "Can get to the site in Leeds each night."),
])
def test_a_place_already_asked_for_in_other_words_is_not_asked_twice(name, description) -> None:
    from types import SimpleNamespace

    from recruiter_ai.intelligence.recruiter_words import with_insisted_place

    near = IdealCandidateCharacteristicLLM(name=name, description=description, importance="must_have", source="explicit")
    understood = [SimpleNamespace(name="Location", description="Near the site", type="constraint", importance="must_have")]
    assert with_insisted_place([near], "Shift supervisor in Leeds. Must live within 30 minutes of the site", understood) == [near]


@pytest.mark.parametrize("brief, quote, importance", [
    ("AE for a SaaS client, London. 60 to 75k base. they sell HR software", "they sell HR software", "preferred"),
    ("AE for a SaaS client, London. 60 to 75k base. they sell HR software", "HR software", "preferred"),
    ("My client does payments, need a backend engineer", "payments", "preferred"),
    # Asked of the person, in the same words or somewhere else.
    ("they sell HR software. must have sold HR software", "HR software", "must_have"),
    ("they must know HR software", "HR software", "must_have"),
    ("Needs experience selling HR software", "selling HR software", "must_have"),
])
def test_what_the_client_sells_is_not_asked_of_the_person(brief, quote, importance) -> None:
    from recruiter_ai.intelligence.recruiter_words import only_what_was_asked

    c = IdealCandidateCharacteristicLLM(name="Domain background", description="Has worked in it.", importance="must_have",
                                        source="explicit", recruiter_quote=quote)
    assert [x.importance for x in only_what_was_asked([c], brief)] == [importance]


def test_a_currency_said_on_its_own_is_about_the_pay() -> None:
    from recruiter_ai.intelligence.understand import facts_said_in

    assert "pay" in facts_said_in("deals 25k+ a year. 3 days a week in the london office. pounds", "London")
    assert "pay" in facts_said_in("its in euros btw", "Berlin")
    # The size of a deal is not the pay, so pay the recruiter already corrected stands.
    assert facts_said_in("must have closed deals of 5m dollars", "London") == []
    assert facts_said_in("deals of 50k gbp and up", "London") == []


def test_the_pay_candidates_read_is_not_in_shorthand() -> None:
    from tests.test_recruiter_run_brief import read
    from recruiter_ai.intelligence.understand import job_facts

    assert job_facts(read(pay="60 to 75k base + comm"), "60 to 75k base + comm\npounds")["pay"] == "£60 to 75k base + commission"
    assert job_facts(read(pay="upto 45L"), "upto 45L")["pay"] == "Up to 45L"
    assert job_facts(read(pay="up to 45L"), "upto 45L")["pay"] == "Up to 45L"


@pytest.mark.parametrize("cited", [True, False])
async def test_a_requirement_said_to_be_shown_shows_the_line_it_rests_on(client, session_factory, cited) -> None:
    """Read as settling nothing at first, then judged "in London" from it: the page said
    "Shown" with no words behind it, to the recruiter and to the client."""
    from uuid import UUID

    from sqlalchemy import select, update

    from tests.test_candidate_journey import seed
    from tests.test_recruiter_run_judging import quoted, store_judgment
    from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment

    line = "Account Executive, Tidywage SaaS, London"
    s = await seed(client, session_factory, f"rerun4-rests-{cited}")
    await store_judgment(session_factory, s, "supported")
    await quoted(session_factory, s, line)
    mine = CandidateEvidence.application_id == UUID(s["app_id"])
    async with session_factory() as ss:
        await ss.execute(update(CandidateEvidence).where(mine).values(state="unknown"))
        ids = list((await ss.execute(select(CandidateEvidence.id).where(mine))).scalars())
        await ss.execute(update(RequirementJudgment).where(RequirementJudgment.application_id == UUID(s["app_id"])).values(evidence_ids=ids if cited else []))
        await ss.commit()
    [r] = (await client.get(f"/v1/applications/{s['app_id']}/story")).json()["requirements"]
    assert (r["verdict"], r["resume"]) == ("shown", [line] if cited else [])  # never a line nobody relied on
