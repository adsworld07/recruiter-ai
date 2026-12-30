# Product Principles — Recruiter AI

These are engineering constraints, not slogans.

## What we are building

An assistant that owns a hiring goal and works until the role is filled.

The recruiter is the **goal setter and exception handler**, not the operator of a recruiting workflow.

The primary question is not “how do I score this resume?” It is:

> What needs to happen next to achieve this hiring goal?

## Outcome first

Optimize hiring outcomes, not AI activity.

Do not optimize for: resumes processed, LLM calls, recommendations produced, time-in-product, dashboard density.

Do optimize for: time to a qualified candidate, quality of who reaches interview, recruiter hours saved, override rate, evidence accuracy, hallucination rate, time-to-hire.

## Complexity hidden, inspectable on demand

Sophisticated backend. Simple frontend.

Never expose embeddings, model names, prompt internals, agent graphs, or scoring weights as the product.

Show: what the assistant understood, found, knew, did not know, decided, why, and what needs the recruiter.

Trust = reliable behavior + inspectability. The activity timeline is the trust surface.

## Evidence over assertion

The assistant may be wrong. It may not pretend.

Unknown is not rejection. Impressive-adjacent is not the required thing. Semantic similarity is not a hiring decision.

## Conversation over configuration

Hiring intent is natural language. The assistant maintains the internal requirement model. Ask only when two interpretations would produce different decisions.

## Automation over interaction

Authorized work happens without asking. Ask for material ambiguity, irreversible/sensitive actions, or genuine judgment.

Three attention levels: silent, digest, attention. Notifications are not the product.

## Human as exception handler

```text
Set goal → assistant works → exception → recruiter decides → assistant continues
```

## Integrations are capabilities, not the product

Value before OAuth. Manual resume upload must be enough for the first slice.

Think: communication, ATS, calendar, sourcing — not Greenhouse-the-product.

## Intelligence non-negotiables

1. Requirements are first-class.
2. Evidence is first-class.
3. Function is first-class.
4. Eligibility before fit. Non-compensatory for must-haves.
5. Unknown ≠ failed.
6. No generic positive compensation.
7. No semantic rescue of a failed core requirement.
8. Screening is investigation, not a score-band stage.
9. Ranking is a consequence of judgment.
10. Never fabricate evidence.
11. Never pretend certainty.
12. Every important decision is explainable after the fact.
13. Recruiter does not need to understand the machinery.
14. Complexity hidden, inspectable.
15. Optimize hiring outcomes.
16. Know when not to act.
17. Know when enough is enough.

## LLM vs deterministic

LLM: understanding, interpretation, evidence interpretation, investigation planning, reasoning, decision synthesis, communication, next-best-action.

Deterministic: authn/z, schema, tool contracts, policy, idempotency, side effects, persistence, audit, security, rate limits.

> The LLM can propose. The system decides whether it is allowed.

## Quality sentence

> The assistant should know what it knows, know what it does not know, and know what to do about the difference.

## Decision test for any change

1. Does this improve hiring outcomes?
2. Does this reduce recruiter work?
3. Does this increase trust without exposing machinery?
4. Does this make the assistant more capable?
5. Does this add configuration? Avoid it.
6. Is the side-effect path deterministic?
7. Can the assistant explain the action?
8. Can it admit uncertainty?
9. Can the action be retried safely?
10. Does the recruiter need to see this?

If a proposal fails (1) and (2), do not build it.
