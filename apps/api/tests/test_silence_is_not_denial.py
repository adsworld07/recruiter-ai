"""F-12 / FD-3: a resume counts against a must-have only when it denies it.

Found live: a resume listing Java and Oracle, silent on Python, was judged to
contradict "Python and PostgreSQL" and the person was marked ineligible."""

from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from recruiter_ai.domain.enums import EvidenceState, RequirementImportance, RequirementType
from recruiter_ai.intelligence.judgment_contracts import enforce_contradiction_contract

REQ_ID = uuid4()


def _req(type_=RequirementType.OTHER):
    return NS(id=REQ_ID, name="Python and PostgreSQL", description="Builds services in Python on PostgreSQL.",
              importance=RequirementImportance.MUST_HAVE, type=type_)


def _run(state, quote, *, req=None, quote_state=None, source_type="resume"):
    q = NS(id=uuid4(), requirement_id=REQ_ID, verified=True, state=(quote_state or state).value, verbatim_text=quote,
           source_type=source_type)
    j = NS(state=state, reason="r", unknowns=[], contradictions=[{"x": 1}], ownership_contradiction=None)
    return enforce_contradiction_contract(req or _req(), j, [q], [q.id])


@pytest.mark.parametrize("state", [EvidenceState.CONTRADICTED, EvidenceState.ABSENT])
@pytest.mark.parametrize("quote", [
    "Skills: Java, Spring Boot, Oracle",
    "Built billing services in Java on Oracle.",
    "Known for notable work on Node",  # "not" and "no" inside words deny nothing
])
def test_naming_another_tool_is_not_a_denial(state, quote):
    out, reason, unknowns, contradictions = _run(state, quote)
    assert out == EvidenceState.UNKNOWN.value
    assert "doesn't say they lack it" in unknowns[-1]["text"]
    assert contradictions == []  # nothing on screen may still call it contradicted


@pytest.mark.parametrize("quote", [
    "tried a small forecast in Python for ticket sales (not deployed).",
    "Led the technical work of five people; ran the weekly review (no direct reports).",
    "Built the importer [not in production",  # cut off by the quote
])
def test_an_aside_about_one_piece_of_work_is_not_a_denial(quote):
    """A bracketed aside about one project must not set someone aside."""
    assert _run(EvidenceState.CONTRADICTED, quote)[0] == EvidenceState.UNKNOWN.value


@pytest.mark.parametrize("quote", [
    "We stored everything in MongoDB, not PostgreSQL.",
    "No professional Python experience yet",
    "I haven't used Python at work",
    "I haven’t used Python at work",
    "Never worked with PostgreSQL",
    "Keen to learn; without hands-on Python",
])
def test_a_denial_in_their_own_words_still_counts(quote):
    assert _run(EvidenceState.CONTRADICTED, quote)[0] == EvidenceState.CONTRADICTED.value
    assert _run(EvidenceState.ABSENT, quote)[0] == EvidenceState.ABSENT.value


def test_a_constraint_can_be_contradicted_by_another_fact():
    req = NS(id=REQ_ID, name="Based in Bengaluru", description="Works from the Bengaluru office.",
             importance=RequirementImportance.MUST_HAVE, type=RequirementType.CONSTRAINT)
    assert _run(EvidenceState.CONTRADICTED, "Based in Berlin", req=req)[0] == EvidenceState.CONTRADICTED.value
