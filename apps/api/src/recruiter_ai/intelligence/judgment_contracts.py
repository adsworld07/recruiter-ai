"""Deterministic contracts applied to every model requirement judgment.

The judge model proposes a state per requirement; these contracts decide what
may persist. They are the only place negative states (ABSENT, CONTRADICTED)
are admitted, because a negative must-have state is what makes a candidate
INELIGIBLE (eligibility.py). The rule for both is the same (D15): a negative
state needs a verified quote that was itself extracted as showing it. Silence,
ambiguity, or quotes that point the other way are never a rejection.

FD-3: and the quote must itself deny the requirement ("MongoDB, not
PostgreSQL"). Naming a different tool says nothing about this one, whatever
the model called it. Constraints (a place, a permit) are the exception: being
based in Berlin does contradict being based in Bengaluru.
"""

from __future__ import annotations

import re
from uuid import UUID

from recruiter_ai.domain.enums import EvidenceState, RequirementType

_NEGATIVE_QUOTE_STATES = {EvidenceState.ABSENT.value, EvidenceState.CONTRADICTED.value}
_POSITIVE_QUOTE_STATES = {EvidenceState.SUPPORTED.value, EvidenceState.PARTIALLY_SUPPORTED.value}

DENIAL = re.compile(
    r"\b(?:no|not|never|none|nor|neither|without|lack(?:s|ed|ing)?|cannot|unfamiliar|nothing|zero)\b|n['’]t\b|\byet to\b|\bnew to\b",
    re.IGNORECASE,
)

# "Prototyped a model (not deployed)" qualifies one piece of work. It can raise a
# question; it never counts as the person saying they lack the experience.
_ASIDE = re.compile(r"\([^)]*(?:\)|$)|\[[^\]]*(?:\]|$)")


def _denied(req, evidence_rows, e_ids: list[UUID]) -> bool:
    """Whether a verified quote, extracted as negative, denies it in so many words."""
    if getattr(req, "type", None) == RequirementType.CONSTRAINT:
        return True
    ids = set(e_ids)
    return any(
        e.id in ids and e.verified and (e.state or "").lower() in _NEGATIVE_QUOTE_STATES
        and DENIAL.search(_ASIDE.sub(" ", e.verbatim_text or ""))
        for e in evidence_rows
    )


def _not_denied(req, state: str, reason: str) -> tuple[str, str, dict]:
    return (
        EvidenceState.UNKNOWN.value,
        f"{reason} [Downgraded from {state.upper()}: the resume doesn't mention it, and silence is not a denial.]",
        {"text": f"The resume doesn't show {req.name}, and doesn't say they lack it."},
    )


def _quote_states(evidence_rows, e_ids: list[UUID]) -> set[str]:
    ids = set(e_ids)
    return {(e.state or "").lower() for e in evidence_rows if e.id in ids and e.verified}


def enforce_contradiction_contract(req, j, evidence_rows, e_ids: list[UUID]):
    """Admit CONTRADICTED / ABSENT only on affirmative verified evidence.

    Returns (state, reason, unknowns, contradictions).
    """
    state_str = j.state.value if hasattr(j.state, "value") else str(j.state)
    reason = j.reason
    unknowns = [{"text": u} for u in (j.unknowns or [])]
    contradictions = [{"text": c} for c in (j.contradictions or [])]

    is_ownership_req = any(
        k in req.name.lower() or (req.description and k in req.description.lower())
        for k in ("ownership", "owner", "accountab")
    )

    if state_str == EvidenceState.CONTRADICTED.value:
        if not e_ids:
            state_str = EvidenceState.UNKNOWN.value
            reason = (
                f"{reason} [Downgraded from CONTRADICTED: Silence or missing information cannot constitute "
                f"affirmative contradiction without verified conflicting evidence.]"
            )
            unknowns.append({
                "text": f"No verified evidence found for {req.name}. Missing information is not proof of absence or failure."
            })
        elif not is_ownership_req and EvidenceState.CONTRADICTED.value not in _quote_states(evidence_rows, e_ids):
            # D15 / J0 (2026-12-04): a must-have can only be CONTRADICTED when a
            # verified quote for it was itself extracted as contradicting it.
            # A judge can read "helped the sales lead" as contradicting
            # "closes deals"; ambiguity is not
            # contradiction, so it becomes "not established" instead.
            state_str = EvidenceState.UNKNOWN.value
            reason = (
                f"{reason} [Downgraded from CONTRADICTED: no verified quote for this requirement was itself "
                f"extracted as contradicting it; ambiguous evidence is not a contradiction.]"
            )
            unknowns.append({"text": f"The evidence for {req.name} is ambiguous; it neither establishes nor rules it out."})
        elif not is_ownership_req and not _denied(req, evidence_rows, e_ids):
            state_str, reason, unknown = _not_denied(req, state_str, reason)
            unknowns.append(unknown)
            contradictions = []
        elif is_ownership_req:
            verified_quotes = [
                e.verbatim_text.strip().lower()
                for e in evidence_rows
                if e.verified and e.verbatim_text
            ]
            has_valid_contradiction = False
            oc = getattr(j, "ownership_contradiction", None)
            if oc and oc.verbatim_text and oc.verbatim_text.strip():
                verbatim = oc.verbatim_text.strip().lower()
                if any(verbatim in vq or vq in verbatim for vq in verified_quotes):
                    has_valid_contradiction = True
                    contradictions.append(
                        {"type": oc.type, "text": oc.verbatim_text, "explanation": oc.explanation}
                    )
            if not has_valid_contradiction:
                state_str = EvidenceState.PARTIALLY_SUPPORTED.value if e_ids else EvidenceState.UNKNOWN.value
                reason = (
                    f"{reason} [Downgraded from CONTRADICTED: Collaboration or absence of an explicit ownership "
                    f"claim does not contradict ownership without affirmative conflicting evidence.]"
                )
                unknowns.append({
                    "text": (
                        "Candidate experience establishes involvement or collaboration, "
                        "but does not affirmatively establish independent ownership nor "
                        "disprove it."
                    )
                })
    elif state_str == EvidenceState.ABSENT.value:
        quote_states = _quote_states(evidence_rows, e_ids) if e_ids else set()
        if not e_ids:
            state_str = EvidenceState.UNKNOWN.value
            reason = (
                f"{reason} [Downgraded from ABSENT: Missing information from silence cannot be inferred as affirmative absence.]"
            )
            unknowns.append({
                "text": f"No verified evidence found for {req.name}. Missing information is not proof of absence or failure."
            })
        elif not (quote_states & _NEGATIVE_QUOTE_STATES):
            # Same rule as CONTRADICTED (D15). ABSENT on a skill must-have makes
            # a candidate INELIGIBLE, so it needs a verified quote extracted as
            # showing the absence. Before this, a judge could call "Kubernetes"
            # absent while the only quote linked to it was "Deployed services
            # on EKS", and the candidate was set aside.
            if quote_states & _POSITIVE_QUOTE_STATES:
                state_str = EvidenceState.PARTIALLY_SUPPORTED.value
                note = "the verified quotes linked to it point towards it"
                unknowns.append({"text": f"Quotes in the resume relate to {req.name}; whether they fully meet it needs a closer look."})
            else:
                state_str = EvidenceState.UNKNOWN.value
                note = "no verified quote for it was extracted as showing it is missing"
                unknowns.append({"text": f"The evidence for {req.name} is ambiguous; it neither establishes nor rules it out."})
            reason = f"{reason} [Downgraded from ABSENT: {note}; absence needs affirmative evidence.]"
        elif not _denied(req, evidence_rows, e_ids):
            state_str, reason, unknown = _not_denied(req, state_str, reason)
            unknowns.append(unknown)
            contradictions = []

    return state_str, reason, unknowns, contradictions


CLAIMED = "Claimed, no detail"
_BOAST = re.compile(
    r"\b(?:single-?handed(?:ly)?|world[- ]class|best[- ]in[- ]class|cutting[- ]edge|revolutioni[sz]\w*|guru|ninja|rock ?star|wizard|visionary|"
    r"unparalleled|unmatched|unrivall?ed|masterminded|10x|thought leader|game[- ]chang\w*|legendary|mastery|undisputed|"
    r"(?:architected|built|designed|created|owned|led|developed|transformed) (?:the|an) entire|"
    r"(?:architected|built|designed|created|owned|led|developed|did|handled) everything|"
    r"every \w+ (?:technolog(?:y|ies)|tools?|stacks?|systems?))\b", re.IGNORECASE)
_DETAIL = re.compile(r"\d(?!0?x\b)|\(|\busing\b|\bvia\b")
_NAMED = re.compile(r"(?<!^)(?<!\bat )(?<!\bfor )(?<!\bof )\b[A-Z][\w+#.]*")


def is_boast(quote: str | None, requirement_name: str) -> bool:
    """Big words and nothing behind them: no number, no tool, no example. "Single-handedly
    moved card payments to Kafka" says what was done; "payments visionary" doesn't."""
    words = (quote or "").strip()
    if not _BOAST.search(words) or _DETAIL.search(re.sub(r"\b10x\b", "", words, flags=re.IGNORECASE)):
        return False
    asked = {w.lower() for w in re.findall(r"\w+", requirement_name)}
    # The requirement is named only inside the big words ("expert in Java and every
    # payment technology"): for this requirement that is a claim, whatever else is named.
    spans = [m.span() for m in _BOAST.finditer(words)]
    hits = [m.span() for w in asked if len(w) >= 4
            for m in re.finditer(rf"\b{re.escape(w[:-1])}\w*", words, re.IGNORECASE)]
    if hits and all(any(s <= a and b <= e for s, e in spans) for a, b in hits):
        return True
    return not any(m.group(0).rstrip(".").lower() not in asked for m in _NAMED.finditer(_BOAST.sub("", words).strip()))


def enforce_claim_contract(req, state: str, reason: str, unknowns: list[dict], evidence_rows, e_ids: list[UUID], resume_text: str | None):
    """A skills list is a claim, not experience (J0 v3, 2026-12-04).

    An experience requirement judged SUPPORTED only on quotes from a skills
    list ("Skills: SaaS sales, quota attainment") becomes PARTIALLY_SUPPORTED.
    Skill-type requirements are unaffected: listing a tool is evidence of the tool.

    The same goes for a boast, whatever the requirement: it is claimed, not shown.
    """
    if state != EvidenceState.SUPPORTED.value or not resume_text or not e_ids:
        return state, reason, unknowns
    quoted = [e for e in evidence_rows if e.id in e_ids and e.verified]
    if quoted and all(getattr(e, "source_type", None) == "resume" and is_boast(e.verbatim_text, req.name) for e in quoted):
        return (
            EvidenceState.PARTIALLY_SUPPORTED.value,
            f"{CLAIMED}: the resume says “{quoted[0].verbatim_text.strip()}” and gives no example, number or tool.",
            unknowns + [{"text": f"{req.name} is claimed without saying what was done; ask for an example."}],
        )
    if (getattr(req, "type", "") or "").lower() != "experience":
        return state, reason, unknowns
    from recruiter_ai.intelligence.segmentation import in_skills_list

    cited = [e for e in evidence_rows if e.id in e_ids and e.verified]
    starts = [(e.source_locator or {}).get("start") for e in cited]
    if not cited or any(not isinstance(s, int) for s in starts):
        return state, reason, unknowns
    if all(in_skills_list(resume_text, s) for s in starts):
        reason = (
            f"{reason} [Downgraded from SUPPORTED: every quote is from a skills list, which is the candidate's "
            f"own claim and does not describe work done.]"
        )
        unknowns = unknowns + [{"text": f"{req.name} is only listed as a skill; the experience itself is not described."}]
        return EvidenceState.PARTIALLY_SUPPORTED.value, reason, unknowns
    return state, reason, unknowns
