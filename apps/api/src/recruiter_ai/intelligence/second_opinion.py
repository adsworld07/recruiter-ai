"""A must-have is held against a candidate only when two judgments agree.

Judging ABSENT or CONTRADICTED on a must-have is what sets a candidate aside
(eligibility.py). It is also where model variance costs most: in the J0 live
run of 2026-12-12, a tech lead whose resume said "(no direct reports)" was
judged to contradict "people management of engineers" and set aside, while
the previous run on the same case sent them to a recruiter. Borderline calls
should land with a person, not flip between runs.

So every negative must-have judgment that survives the deterministic
contracts gets one focused, independent second reading (it is not shown the
first verdict). The negative stands only if the second reading also finds the
requirement absent or contradicted AND quotes text that is verifiably in the
candidate's own material. Otherwise the requirement becomes "partly shown" or
"not established", and the candidate goes to a question or a person.

This costs one model call per negative must-have, only for candidates heading
for "not progressing".
"""

from __future__ import annotations

import logging

from pydantic import BaseModel

from recruiter_ai.domain.enums import EvidenceState, RequirementImportance
from recruiter_ai.intelligence.verifier import verify_span
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask

logger = logging.getLogger(__name__)

SECOND_OPINION_VERSION = "second-opinion-v1"
_NEGATIVE = {EvidenceState.ABSENT.value, EvidenceState.CONTRADICTED.value}

SYSTEM = (
    "You are checking one requirement for one candidate. A candidate is set aside only if their own resume or "
    "answers AFFIRMATIVELY show they do not meet this must-have. Silence, missing detail, related or partial "
    "experience, or a different but adjacent setup is NOT enough: say 'unknown', 'adjacent' or "
    "'partially_supported' instead.\n"
    "Return state as one of: supported, partially_supported, adjacent, unknown, absent, contradicted.\n"
    "If and only if you answer absent or contradicted, give 'quote': text copied exactly, character for "
    "character, from the candidate material that shows it. Keep 'reason' to one sentence."
)


TWO_READINGS = "Two readings disagreed on"

class SecondOpinionResult(BaseModel):
    state: EvidenceState | None = None
    reason: str = ""
    quote: str | None = None


async def confirm_negative_judgments(
    llm,
    *,
    requirements,
    judgments,
    evidence_rows,
    candidate_text: str,
    original_texts: list[str],
) -> list[dict]:
    """Second-read every negative must-have judgment in ``judgments`` (mutated
    in place). ``candidate_text`` is the masked material the model reads;
    ``original_texts`` are the unmasked sources a quote must be found in.
    Returns one trace entry per check."""
    by_id = {r.id: r for r in requirements}
    trace: list[dict] = []
    for j in judgments:
        req = by_id.get(j.requirement_id)
        if req is None or req.importance != RequirementImportance.MUST_HAVE:
            continue
        if j.state not in _NEGATIVE:
            continue
        quotes = [
            f"- {e.verbatim_text}" for e in evidence_rows
            if e.requirement_id == req.id and e.verified and e.verbatim_text
        ]
        res = await llm.complete_structured(
            task=LLMTask.JUDGE,
            response_model=SecondOpinionResult,
            messages=[
                EnvelopeMessage(trust=ContentTrust.SYSTEM, text=SYSTEM),
                EnvelopeMessage(
                    trust=ContentTrust.RECRUITER_INTENT,
                    text=f"Must-have: {req.name}\nWhat it means: {req.description or req.name}",
                ),
                EnvelopeMessage(
                    trust=ContentTrust.TOOL_RESULT,
                    text="Verified quotes linked to this requirement:\n" + ("\n".join(quotes) or "(none)"),
                ),
                EnvelopeMessage(trust=ContentTrust.UNTRUSTED_CANDIDATE, text=f"Candidate material:\n{candidate_text}"),
            ],
        )
        out = res.output
        entry = {"requirement_id": str(req.id), "first": j.state, "second": out.state.value if out.state else None}
        if out.state is None:
            # No usable second reading (e.g. a scripted provider): leave as judged.
            entry["outcome"] = "kept (no second reading)"
            trace.append(entry)
            continue
        quote_ok = bool(out.quote) and any(verify_span(out.quote, t) for t in original_texts if t)
        if out.state.value in _NEGATIVE and quote_ok:
            entry["outcome"] = "confirmed"
            trace.append(entry)
            continue
        if out.state.value in (EvidenceState.SUPPORTED.value, EvidenceState.PARTIALLY_SUPPORTED.value):
            new_state = EvidenceState.PARTIALLY_SUPPORTED.value  # one reading never establishes a must-have
        elif out.state.value == EvidenceState.ADJACENT.value:
            new_state = EvidenceState.ADJACENT.value
        else:
            new_state = EvidenceState.UNKNOWN.value
        why = (
            "a second reading did not find it absent or contradicted"
            if out.state.value not in _NEGATIVE
            else "a second reading could not quote text showing it"
        )
        j.reason = f"{j.reason} [Not held against the candidate: {why} ({out.reason.strip()[:300]}).]"
        j.unknowns = list(j.unknowns or []) + [
            {"text": f"{TWO_READINGS} {req.name}; a recruiter or a question should settle it."}
        ]
        j.contradictions = []
        j.state = new_state
        entry["outcome"] = f"downgraded to {new_state}"
        trace.append(entry)
    return trace
