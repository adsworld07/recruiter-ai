"""J1 (G-03): deterministic requirement identity and completeness."""

from __future__ import annotations

import itertools
from types import SimpleNamespace
from uuid import uuid4

from recruiter_ai.domain.enums import CandidateFunctionMatch, EligibilityStatus, EvidenceState
from recruiter_ai.intelligence.eligibility import determine_eligibility
from recruiter_ai.intelligence.requirement_identity import (
    assign_keys,
    reconcile_judgments,
    render_requirement_list,
    resolve,
)


def _req(name: str, importance: str = "must_have", type_: str = "skill"):
    return SimpleNamespace(id=uuid4(), name=name, description=f"{name} desc", importance=importance, type=type_)


def _j(state: str, key: str | None = None, name: str | None = None):
    return SimpleNamespace(requirement_key=key, requirement_name=name, state=EvidenceState(state))


def test_keys_follow_stored_order_and_render() -> None:
    reqs = [_req("Python"), _req("PostgreSQL"), _req("Kubernetes", "nice_to_have")]
    keyed = assign_keys(reqs)
    assert list(keyed) == ["R1", "R2", "R3"] and keyed["R2"] is reqs[1]
    rendered = render_requirement_list(keyed)
    assert "- R1: Python (must_have)" in rendered and "- R3: Kubernetes (nice_to_have)" in rendered


def test_resolution_is_key_first_then_exact_name_only() -> None:
    reqs = [_req("Python"), _req("PostgreSQL")]
    keyed = assign_keys(reqs)
    assert resolve(keyed, "R2", None) is reqs[1]
    assert resolve(keyed, " R1 ", "PostgreSQL") is reqs[0]  # key wins
    assert resolve(keyed, None, "PostgreSQL") is reqs[1]  # exact name fallback
    assert resolve(keyed, None, "postgresql") is None  # nothing fuzzy
    assert resolve(keyed, None, "Postgres") is None
    assert resolve(keyed, "R9", None) is None
    dup = assign_keys([_req("Python"), _req("Python")])
    assert resolve(dup, None, "Python") is None  # ambiguous name never guessed


def test_reconcile_gives_exactly_one_judgment_per_requirement() -> None:
    reqs = [_req("A"), _req("B"), _req("C"), _req("D")]
    keyed = assign_keys(reqs)
    out, stats = reconcile_judgments(keyed, [
        _j("supported", key="R1"),
        _j("supported", key="R1"),                 # duplicate, same state -> merged
        _j("supported", key="R2"),
        _j("absent", name="B"),                    # conflicting with R2 -> not assessable
        _j("supported", key="R7"),                 # unknown -> unresolved, ignored
        _j("partially_supported", name="Missing"),  # unknown name -> unresolved
    ])
    assert [o.requirement for o in out] == reqs
    assert out[0].judgment is not None and out[0].issue is None
    assert out[1].judgment is None and out[1].issue == "conflicting"
    assert out[2].issue == "missing" and out[3].issue == "missing"
    assert stats.duplicates_merged == 1 and stats.unresolved == 2
    assert stats.conflicting == ["R2"] and stats.missing == ["R3", "R4"]


def test_no_model_output_can_make_an_unjudged_must_have_eligible() -> None:
    """Exhaustive over states for 2 must-haves + 1 nice-to-have, with each
    requirement either judged or omitted by the model."""
    reqs = [_req("A"), _req("B"), _req("C", "nice_to_have")]
    keyed = assign_keys(reqs)
    choices = [None] + list(EvidenceState)
    for combo in itertools.product(choices, repeat=3):
        llm = [_j(state.value, key=key) for key, state in zip(keyed, combo) if state is not None]
        reconciled, _ = reconcile_judgments(keyed, llm)
        stored = [
            SimpleNamespace(
                requirement_id=item.requirement.id,
                state=(item.judgment.state.value if item.judgment else EvidenceState.NOT_ASSESSABLE.value),
            )
            for item in reconciled
        ]
        assert len(stored) == len(reqs)
        result = determine_eligibility(stored, reqs, CandidateFunctionMatch.KNOWN_MATCH)
        if combo[0] is None or combo[1] is None:
            assert result.status != EligibilityStatus.ELIGIBLE, combo


def test_eligibility_checks_every_must_have_even_without_judgments() -> None:
    reqs = [_req("A"), _req("B")]
    only_a = [SimpleNamespace(requirement_id=reqs[0].id, state=EvidenceState.SUPPORTED.value)]
    result = determine_eligibility(only_a, reqs, CandidateFunctionMatch.KNOWN_MATCH)
    assert result.status == EligibilityStatus.PENDING
    both = only_a + [SimpleNamespace(requirement_id=reqs[1].id, state=EvidenceState.SUPPORTED.value)]
    assert determine_eligibility(both, reqs, CandidateFunctionMatch.KNOWN_MATCH).status == EligibilityStatus.ELIGIBLE


async def test_pipeline_stores_one_judgment_per_requirement_and_drops_unlinked_evidence(
    settings, session_factory, tmp_path, monkeypatch
) -> None:
    """Real pipeline with a model that misnames, duplicates and contradicts itself."""
    import json
    import sys
    from pathlib import Path

    from sqlalchemy import select

    from recruiter_ai.domain.models.evidence import CandidateEvidence
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    repo_root = Path(__file__).resolve().parents[3]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = load_cases(repo_root / "evals" / "cases" / "j0")["be-01-positive"]

    class Messy(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            outputs = {
                "ExtractResult": {
                    "spans": [
                        {"requirement_key": "R1", "verbatim_text": "Built and operated Python (FastAPI) backend services handling card payments in production.", "proposed_state": "supported"},
                        {"requirement_key": "R9", "verbatim_text": "Designed PostgreSQL schemas", "proposed_state": "supported"},
                        {"requirement_name": "Postgres", "verbatim_text": "tuned slow queries", "proposed_state": "supported"},
                    ],
                    "candidate_function_source_spans": ["Senior Software Engineer"],
                },
                "JudgeResult": {
                    "judgments": [
                        {"requirement_key": "R1", "state": "supported", "reason": "ok"},
                        {"requirement_key": "R1", "state": "supported", "reason": "dup"},
                        {"requirement_key": "R2", "state": "supported", "reason": "a"},
                        {"requirement_key": "R2", "state": "absent", "reason": "b"},
                        {"requirement_name": "Kubernetez", "state": "supported", "reason": "misnamed"},
                    ],
                    "function_match": "known_match",
                    "function_reason": "x",
                },
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
                "PlanInvestigationResult": {"investigate": False, "reason": "x"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }
            return json.dumps(outputs.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Messy("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]
    assert record["requirement_states"] == {"R1": "supported", "R2": "not_assessable", "R3": "not_assessable"}
    assert record["lane"] != "1" and record["eligibility"] != "eligible"  # R2 must-have unresolved
    assert record["identity"]["conflicting_requirement_keys"] == ["R2"]
    assert record["identity"]["missing_requirement_keys"] == ["R3"]
    # Only the R1 span was linkable; the R9 and misnamed spans were not stored.
    req_evidence = [e for e in record["evidence"] if e["type"] == "requirement"]
    assert [e["requirement_key"] for e in req_evidence] == ["R1"]
