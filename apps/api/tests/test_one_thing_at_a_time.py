"""F-22: two skills in one must-have make someone with one of them look half
qualified. F-29: a screening question about five things gets no clear answer."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from recruiter_ai.agents.investigation import InvestigationAgent, bundled
from recruiter_ai.intelligence.understand import keep_apart, split_requirement
from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM, PlanScreeningResult, ProposedRequirementLLM


def names(name: str, kind="skill") -> list[str]:
    return [r.name for r in split_requirement(ProposedRequirementLLM(name=name, description=name, importance="must_have", type=kind))]


@pytest.mark.parametrize(("name", "want"), [
    ("Python and PostgreSQL", ["Python", "PostgreSQL"]),
    ("React, TypeScript and Node.js", ["React", "TypeScript", "Node.js"]),
    ("AWS & Terraform", ["AWS", "Terraform"]),
    ("Python or Go", ["Python or Go"]),  # either will do: one requirement
    ("Owning services in production and on call", ["Owning services in production and on call"]),
    ("Research and Development", ["Research and Development"]),
    ("Health and Safety", ["Health and Safety"]),
    ("Python", ["Python"]),
])
def test_one_testable_requirement_per_line(name, want) -> None:
    assert names(name) == want


def test_only_skills_are_split_and_the_words_around_them_are_kept() -> None:
    assert names("Pune and Mumbai", "constraint") == ["Pune and Mumbai"]
    parts = split_requirement(ProposedRequirementLLM(
        name="Python and PostgreSQL", description="Five years of Python and PostgreSQL in production", importance="must_have", type="skill"))
    assert [(p.importance.value, p.description) for p in parts] == [("must_have", "Five years of Python and PostgreSQL in production")] * 2


BEN = ("Can you describe a high-throughput system you built, how you tuned PostgreSQL, the query optimisation you did, "
       "your on-call rotation, and how you handled incident management?")
ONE = "Tell us about a time you were on call for a service you built. What broke, and what did you do?"


def test_what_counts_as_several_questions_at_once() -> None:
    assert bundled(BEN) and bundled("What did you build? Who used it? How big was it? Why?")
    assert not bundled(ONE) and not bundled("Have you run PostgreSQL in production yourself?")


class Says:
    def __init__(self, *questions):
        self.questions, self.calls = list(questions), 0

    async def complete_structured(self, **_):
        self.calls += 1
        return SimpleNamespace(output=PlanScreeningResult(purpose="p", first_question=self.questions.pop(0), reason="r"), trace=None)


GAPS = [SimpleNamespace(requirement_id=None, requirement_name="On-call experience", importance="must_have", current_state="unknown",
                        reason="Not mentioned", target_type="requirement")]


async def test_a_question_about_everything_is_asked_again_then_replaced() -> None:
    llm = Says(BEN, ONE)
    assert (await InvestigationAgent(llm).plan_screening_session(GAPS)).first_question == ONE and llm.calls == 2
    llm = Says(BEN, BEN)
    q = (await InvestigationAgent(llm).plan_screening_session(GAPS)).first_question
    assert "On-call experience" in q and not bundled(q) and llm.calls == 2
    llm = Says(ONE)
    assert (await InvestigationAgent(llm).plan_screening_session(GAPS)).first_question == ONE and llm.calls == 1


def test_the_draft_of_what_to_look_for_does_not_merge_them_again() -> None:
    """The recruiter named Python and PostgreSQL separately; the second model
    call wrote "Python & PostgreSQL Expertise". Seen in a live walk."""
    def c(name):
        return IdealCandidateCharacteristicLLM(name=name, description="Both.", importance="must_have", source="explicit")

    said = {"Python": "Proficiency in Python", "PostgreSQL": "Runs PostgreSQL"}
    out = keep_apart([c("Python & PostgreSQL Expertise"), c("Production Ownership & On-Call"), c("Fintech & Payments Domain")], said)
    assert [(x.name, x.description) for x in out] == [
        ("Python", "Proficiency in Python"), ("PostgreSQL", "Runs PostgreSQL"),
        ("Production Ownership & On-Call", "Both."), ("Fintech & Payments Domain", "Both.")]
    assert all(x.importance == "must_have" for x in out)
    # Already there on its own: not listed twice.
    assert [x.name for x in keep_apart([c("Python"), c("Python and PostgreSQL")], said)] == ["Python", "PostgreSQL"]
    assert [x.name for x in keep_apart([c("Python or PostgreSQL")], said)] == ["Python or PostgreSQL"]
