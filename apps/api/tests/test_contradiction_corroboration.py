"""D15 / J0 finding (2026-12-04): a must-have is CONTRADICTED only when a
verified quote for it was itself extracted as contradicting it. The live
baseline's false rejections came from reading ambiguous evidence
("Helped the sales lead with two large customers") as a contradiction."""

from uuid import uuid4

from recruiter_ai.domain.enums import EvidenceState
from recruiter_ai.domain.models.evidence import CandidateEvidence
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.llm.schemas import RequirementJudgmentLLM
from recruiter_ai.twin.runtime import enforce_contradiction_contract

REQ = Requirement(id=uuid4(), name="Closes enterprise deals", description="Has closed enterprise deals as the lead seller.",
                  importance="must_have", type="experience")


def _ev(state: str, verified: bool = True, text: str = "Helped the sales lead with two large customers.") -> CandidateEvidence:
    return CandidateEvidence(id=uuid4(), requirement_id=REQ.id, evidence_type="requirement", state=state, verified=verified,
                             verbatim_text=text)


def _judge(state: EvidenceState) -> RequirementJudgmentLLM:
    return RequirementJudgmentLLM(requirement_key="R1", state=state, reason="model reason")


def test_uncorroborated_contradiction_becomes_not_established() -> None:
    ev = [_ev("adjacent")]
    state, reason, unknowns, _ = enforce_contradiction_contract(REQ, _judge(EvidenceState.CONTRADICTED), ev, [ev[0].id])
    assert state == EvidenceState.UNKNOWN.value
    assert "ambiguous evidence is not a contradiction" in reason and unknowns


def test_corroborated_contradiction_stands() -> None:
    # FD-3 (2026-12-15): corroborated means the quote denies it, not only that it was labelled so.
    ev = [_ev("contradicted", text="Prepared quotes; did not close deals.")]
    state, *_ = enforce_contradiction_contract(REQ, _judge(EvidenceState.CONTRADICTED), ev, [ev[0].id])
    assert state == EvidenceState.CONTRADICTED.value


def test_unverified_contradicting_quote_does_not_count() -> None:
    ev = [_ev("contradicted", verified=False), _ev("adjacent")]
    state, *_ = enforce_contradiction_contract(REQ, _judge(EvidenceState.CONTRADICTED), ev, [ev[1].id])
    assert state == EvidenceState.UNKNOWN.value


def test_other_states_are_untouched() -> None:
    ev = [_ev("adjacent")]
    for s in (EvidenceState.SUPPORTED, EvidenceState.PARTIALLY_SUPPORTED):
        state, *_ = enforce_contradiction_contract(REQ, _judge(s), ev, [ev[0].id])
        assert state == s.value
