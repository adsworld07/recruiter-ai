"""A skills list is a claim, not experience (J0 v3).

The experience can say somebody else closed the deals while the skills list says
"SaaS sales, target setting". The list alone is not proof of closing.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from recruiter_ai.intelligence.segmentation import in_skills_list
from recruiter_ai.twin.runtime import enforce_claim_contract

AE_RESUME = (
    "Chloe Synthetic\n"
    "Account Executive, Example Office Supplies (2021 - present)\n"
    "Sold printers with a partner; my manager closed every deal and I wrote the offers.\n"
    "Skills: SaaS sales, target setting, whole-cycle selling, Salesforce\n"
)

SECTIONED = (
    "Sam Synthetic\n\n"
    "Experience\n"
    "Account Executive, Contoso (2019 - present)\n"
    "Closed $1.2M of new B2B SaaS ARR against a $1M quota in 2023.\n\n"
    "Core Skills\n"
    "Full-cycle sales, Salesforce, MEDDIC\n"
)


def _at(text: str, quote: str) -> int:
    return text.index(quote)


@pytest.mark.parametrize(
    "text,quote,expected",
    [
        (AE_RESUME, "SaaS sales, target setting", True),
        (AE_RESUME, "Skills: SaaS sales", True),
        (AE_RESUME, "my manager closed every deal", False),
        (SECTIONED, "Full-cycle sales, Salesforce", True),
        (SECTIONED, "Closed $1.2M of new B2B SaaS ARR", False),
        ("Technical skills - Python, Go\n", "Python", True),
        ("Key competencies: negotiation\n", "negotiation", True),
        ("Built a skills matrix for the team: 40 engineers\n", "40 engineers", False),
    ],
)
def test_skills_list_detection(text, quote, expected) -> None:
    assert in_skills_list(text, _at(text, quote)) is expected


def test_skills_list_detection_handles_bad_input() -> None:
    assert in_skills_list(None, 0) is False
    assert in_skills_list("abc", None) is False
    assert in_skills_list("abc", 99) is False


def _req(type_: str = "experience"):
    return SimpleNamespace(id=uuid4(), name="Closing B2B SaaS deals against quota", type=type_)


def _ev(text: str, quote: str, verified: bool = True):
    start = text.index(quote)
    return SimpleNamespace(id=uuid4(), verified=verified, source_locator={"start": start, "end": start + len(quote)})


def test_experience_backed_only_by_a_skills_list_is_partly_shown() -> None:
    ev = _ev(AE_RESUME, "SaaS sales, target setting")
    state, reason, unknowns = enforce_claim_contract(_req(), "supported", "Listed.", [], [ev], [ev.id], AE_RESUME)
    assert state == "partially_supported"
    assert "skills list" in reason
    assert any("only listed as a skill" in u["text"] for u in unknowns)


def test_experience_described_in_work_history_stays_supported() -> None:
    work = _ev(SECTIONED, "Closed $1.2M of new B2B SaaS ARR")
    skills = _ev(SECTIONED, "Full-cycle sales, Salesforce")
    state, _, _ = enforce_claim_contract(_req(), "supported", "x", [], [work, skills], [work.id, skills.id], SECTIONED)
    assert state == "supported"


def test_a_listed_tool_still_proves_a_skill_requirement() -> None:
    ev = _ev(SECTIONED, "Full-cycle sales, Salesforce")
    state, _, _ = enforce_claim_contract(_req("skill"), "supported", "x", [], [ev], [ev.id], SECTIONED)
    assert state == "supported"


@pytest.mark.parametrize("state", ["partially_supported", "unknown", "contradicted", "absent"])
def test_only_supported_is_ever_changed(state) -> None:
    ev = _ev(AE_RESUME, "SaaS sales")
    assert enforce_claim_contract(_req(), state, "x", [], [ev], [ev.id], AE_RESUME)[0] == state


def test_unplaceable_quotes_leave_the_judgment_alone() -> None:
    ev = SimpleNamespace(id=uuid4(), verified=True, source_locator=None)
    assert enforce_claim_contract(_req(), "supported", "x", [], [ev], [ev.id], AE_RESUME)[0] == "supported"
    assert enforce_claim_contract(_req(), "supported", "x", [], [ev], [ev.id], None)[0] == "supported"
