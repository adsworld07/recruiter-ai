"""Recruiter run, second live pass (24 Dec 2026): what still went wrong after the release.

Every person here is made up for the test; none is from the recruiter run."""

from __future__ import annotations

import pytest

from tests.test_recruiter_run_chat import _ask, room  # noqa: F401
from tests.test_recruiter_run_judging import VAGUE, settle
from tests.test_sim_p10_experience_sum import TODAY
from recruiter_ai.domain import client_words, compensation
from recruiter_ai.twin.search_room import routing

# ------------------------------------------------------------------ promoted inside one company

PROMOTED = """TARA TESTCASE
Pune

EXPERIENCE
Staff Engineer, Harbourline Insurance, Pune
Aug 2022 - Present
Runs the policy service.
Software Engineer, Harbourline Insurance, Pune
Nov 2016 - Jul 2022
Claims APIs.
"""


def test_a_promotion_inside_one_company_keeps_the_field() -> None:
    j, _ = settle(PROMOTED, "5+ years of backend engineering experience", "supported")
    assert j.state == "supported"
    assert j.reason.startswith("Jobs on the resume add up to 10 years") and "Not counted" not in j.reason


@pytest.mark.parametrize("text", [
    VAGUE,  # another employer: nothing says it was the same work
    PROMOTED.replace("Software Engineer, Harbourline", "Product Manager, Harbourline"),
    PROMOTED.replace("Staff Engineer, Harbourline", "Staff Lead, Harbourline"),
])
def test_an_open_title_is_not_guessed_without_the_same_company_and_field(text) -> None:
    j, _ = settle(text, "8+ years of backend engineering experience")
    assert j.state != "supported"


def test_the_job_held_now_is_shown_even_when_its_title_names_no_field() -> None:
    assert client_words.job_now(VAGUE, TODAY) == "Senior Engineer, Harbourline Insurance, Aug 2022 - Present"


def test_dates_with_no_title_beside_them_say_nothing_about_a_job_now() -> None:
    assert client_words.job_now("EXPERIENCE\nAug 2022 - Present\n", TODAY) is None


# ------------------------------------------------------------------ pay written "35 L"


@pytest.mark.parametrize("line,wanted", [
    ("Looking for 35 L.", "35 L"),
    ("Expecting 32L", "32L"),
    ("I am looking for 30-34 L", "30-34 L"),
])
def test_pay_in_l_is_read_and_kept_from_the_client(line: str, wanted: str) -> None:
    text = f"ASHA TESTCASE\nPune\n{line}\nNotice period: 30 days"
    assert compensation.from_resume(text)["expected_ctc"]["text"] == wanted
    assert wanted not in compensation.without_pay(text)
    assert compensation.lakhs(wanted)[1] in (35.0, 32.0, 34.0)


@pytest.mark.parametrize("line", ["Looking for 5 leads", "Processed 35 L transactions a day", "Looking for 2 L-shaped offices"])
def test_other_things_counted_in_l_are_not_pay(line: str) -> None:
    assert compensation.from_resume(line) == {} and compensation.without_pay(line) == line


# ------------------------------------------------------------------ "remove that must-have", in chat

REQS = ["Quota attainment", "Python"]


@pytest.mark.parametrize("q", [
    "remove the quota attainment must have",
    "please drop quota attainment",
    "add it as a must have",
    "can you make python a nice to have?",
    "add kafka as a must-have too",
    "python is no longer required",
    "driving licence is now mandatory",
    "how do i change the must-haves?",
    "delete the python requirement",
])
def test_a_request_to_change_the_must_haves_is_seen_as_one(q: str) -> None:
    assert routing.asks_to_change_requirements(q, REQS)


@pytest.mark.parametrize("q", [
    "is python a must-have?",
    "what are the must-haves?",
    "who meets every must-have?",
    "drop everyone who misses a must-have",
    "add a note that Grace has every must-have",
    "make a list of the must-haves",
    "drop Grace Adeyemi",
    "why was Grace rejected on a must-have?",
    "is python required?",
    "put Grace on hold, python is required",
    "remove Grace, she misses a must-have",
])
def test_other_questions_about_must_haves_are_not(q: str) -> None:
    assert not routing.asks_to_change_requirements(q, REQS)


@pytest.mark.parametrize("q", ["remove the quota attainment must have", "add it as a must have"])
async def test_the_twin_says_nothing_changed_and_where_to_change_it(client, room, q) -> None:  # noqa: F811
    msg = await _ask(client, room, q)
    text = " ".join(b.get("content") or b.get("message") or "" for b in msg["blocks"])
    assert text.startswith("Nothing has changed.")
    assert "More" in text and "What to look for" in text
    assert "is a must-have for this role" not in text


# ------------------------------------------------------------------ words after a screening answer


@pytest.mark.parametrize(("state", "stop", "words"), [
    ("supported", True, "Every must-have is settled now."),
    ("contradicted", True, "Every must-have is settled now."),
    ("adjacent", False, "Payroll systems is still open."),
    (None, False, "Payroll systems is still open."),
])
def test_what_the_answer_settled_is_said_in_plain_words(state, stop, words) -> None:
    from types import SimpleNamespace as N
    from uuid import uuid4

    from recruiter_ai.intelligence.screening import determine_screening_sufficiency

    req = N(id=uuid4(), name="Payroll systems", importance="must_have")
    judged = [N(requirement_id=req.id, state=state)] if state else []
    assert determine_screening_sufficiency([req], judged, None) == (stop, words)


# ------------------------------------------------------------------ writing the brief


def asked(name: str, quote: str, **kw):
    from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM

    return IdealCandidateCharacteristicLLM(**{**dict(name=name, description=name, importance="must_have", source="explicit", recruiter_quote=quote), **kw})


def names(found) -> list[str]:
    return [c.name for c in found]


def test_a_figure_replaces_the_loose_word_it_explains() -> None:
    from recruiter_ai.intelligence.recruiter_words import with_figures

    big, figure, card = asked("Large sites", "big sites"), asked("Sites of £5m or more", "5m or more"), asked("CSCS card", "CSCS card")
    pairs = [("Sites of £5m or more", "Large sites")]
    assert names(with_figures([big, figure, card], pairs)) == ["Sites of £5m or more", "CSCS card"]
    assert names(with_figures([figure, card, big], pairs)) == ["Sites of £5m or more", "CSCS card"]


def test_the_years_beside_a_loose_word_are_not_its_figure() -> None:
    """"Run big sites, 6 yrs+": the years are listed on their own."""
    from recruiter_ai.intelligence.recruiter_words import with_figures

    big, exact = asked("Large sites", "run big sites, 6 yrs+"), asked("Sites of £5m or more", "5m or more")
    years, pairs = asked("Six years in the job", "6 yrs+"), [("Sites of £5m or more", "Large sites")]
    assert names(with_figures([big, years, exact], pairs)) == ["Sites of £5m or more", "Six years in the job"]
    # Nothing else carries the six years: they must not go with the loose word.
    assert names(with_figures([big, exact], pairs)) == ["Large sites", "Sites of £5m or more"]


def test_one_need_keeps_everything_both_lines_said() -> None:
    from recruiter_ai.intelligence.recruiter_words import with_figures

    ran = asked("Mid-size site delivery", "actually ran mid-size sites", description="Has personally run mid-size sites.")
    size = asked("Site value", "sites worth 5m or more", description="Has worked on sites of £5m or more.")
    [one] = with_figures([ran, size], [("Site value", "Mid-size site delivery")])
    assert one.name == "Mid-size site delivery"  # "Site value" alone says neither the work nor the figure
    assert one.description == "Has personally run mid-size sites. Here that means: has worked on sites of £5m or more."
    assert one.recruiter_quote == "actually ran mid-size sites"


@pytest.mark.parametrize("pair", [
    # The first has a figure of its own: two things a resume answers separately.
    (("Six years on big sites", "6 years on big sites", {}), ("Sites of £5m or more", "5m or more", {})),
    # No figure at all: the model only thinks the two are alike.
    (("Large sites", "big sites", {}), ("Complex sites", "complex", {})),
    # Wanted, but not needed: it must not take the place of what is needed.
    (("Large sites", "big sites", {}), ("Sites of £5m or more", "ideally 5m", {"importance": "preferred"})),
])
def test_two_things_asked_for_stay_two(pair) -> None:
    from recruiter_ai.intelligence.recruiter_words import with_figures

    both = [asked(n, q, **kw) for n, q, kw in pair]
    assert names(with_figures(both, [(both[1].name, both[0].name)])) == names(both)
    assert names(with_figures(both, [(both[1].name, "Budgets")])) == names(both)  # a line that isn't there


@pytest.mark.parametrize(("sent", "left"), [
    ({"content": "java, kotlin or go. python only wont work"}, []),
    # One card answered with a click: the other still waits.
    ({"clarification_answers": [{"clarification_id": "c1", "selected_options": ["a"]}]}, ["c2"]),
])
async def test_a_question_answered_in_their_own_words_goes_away(client, session_factory, app, sent, left) -> None:
    from types import SimpleNamespace as N
    from uuid import UUID

    from sqlalchemy import select

    from tests.conftest import register_user
    from recruiter_ai.domain.models.hiring import Role
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.http.routes.hiring_goals import ChatResponseLLM

    class Quiet:
        async def complete_structured(self, *, task, response_model, messages, **kw):
            if response_model is ChatResponseLLM:
                return N(output=ChatResponseLLM(response="Got it.", is_ready_to_draft=False, clarifications=[]))
            raise RuntimeError("not read in this test")

    await register_user(client, email="r@open-q.example.com", organization_name="OpenQ")
    gid = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "java or similar"})).json()["id"]
    card = lambda i: {"id": i, "question": f"How strict is {i}?", "reason": "x", "input_type": "single_select", "options": [{"id": "a", "label": "Strict"}]}  # noqa: E731
    async with session_factory() as ss:
        role = (await ss.execute(select(Role).where(Role.hiring_goal_id == UUID(gid)))).scalar_one()
        role.structured = {**(role.structured or {}), "active_clarifications": [card("c1"), card("c2")]}
        await ss.commit()
    app.dependency_overrides[get_llm] = Quiet
    res = await client.post(f"/v1/hiring-goals/{gid}/chat", json=sent)
    assert res.status_code == 200, res.text
    async with session_factory() as ss:
        role = (await ss.execute(select(Role).where(Role.hiring_goal_id == UUID(gid)))).scalar_one()
        assert [c["id"] for c in role.structured["active_clarifications"]] == left


async def test_a_sign_written_as_code_is_read_as_the_sign() -> None:
    from types import SimpleNamespace as N

    from recruiter_ai.intelligence.generate_job import synthesize_ideal_candidate
    from recruiter_ai.llm.schemas import IdealCandidateDraftResult

    class Writes:
        async def complete_structured(self, **kw):
            return N(output=IdealCandidateDraftResult(narrative="Ran sites of &pound;5m.", characteristics=[asked("Sites of &pound;5m or more", "sites of 5m")]))

    out = await synthesize_ideal_candidate(N(description_raw="must have run sites of 5m, pounds"), "", [], Writes())
    assert out.narrative == "Ran sites of £5m." and names(out.characteristics) == ["Sites of £5m or more"]


class Drafts:
    """Answers the draft, then the question of which lines give a size, and of what."""

    def __init__(self, characteristics, sizes=(), fails: bool = False) -> None:
        self.characteristics, self.sizes, self.fails, self.asked = characteristics, sizes, fails, 0

    async def complete_structured(self, *, response_model, **kw):
        from types import SimpleNamespace as N

        from recruiter_ai.llm.gateway import TransientProviderError
        from recruiter_ai.llm.schemas import IdealCandidateDraftResult

        if response_model is IdealCandidateDraftResult:
            return N(output=IdealCandidateDraftResult(narrative="x", characteristics=self.characteristics))
        self.asked += 1
        if self.fails:
            raise TransientProviderError("busy", 503)
        return N(output=response_model.model_validate({"sizes": [{"line": a, "size_of": b, "said_as": c} for a, b, c in self.sizes]}))


async def drafted(llm) -> list[str]:
    from types import SimpleNamespace as N

    from recruiter_ai.intelligence.generate_job import synthesize_ideal_candidate

    words = "must have run big sites. sites worth 5m or more. must hold a CSCS card"
    return names((await synthesize_ideal_candidate(N(description_raw=words), "", [], llm)).characteristics)


BOTH = [asked("Big sites", "big sites"), asked("Site value", "sites worth 5m or more"), asked("CSCS card", "CSCS card")]


async def test_one_need_said_twice_is_one_must_have() -> None:
    assert await drafted(Drafts(BOTH, [(1, "sites", "loose_word"), (2, "Sites", "figure"), (9, "sites", "figure")])) == ["Big sites", "CSCS card"]


async def test_two_needs_stay_two_when_the_figure_is_about_something_else() -> None:
    assert await drafted(Drafts(BOTH, [(1, "sites", "loose_word"), (2, "budgets", "figure")])) == names(BOTH)


async def test_the_draft_stands_when_the_second_question_fails() -> None:
    assert await drafted(Drafts(BOTH, fails=True)) == names(BOTH)


async def test_nothing_more_is_asked_when_there_is_no_figure() -> None:
    llm = Drafts([BOTH[0], BOTH[2]])
    assert await drafted(llm) == ["Big sites", "CSCS card"] and llm.asked == 0
