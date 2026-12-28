# ADR 0005 — Eligibility before fit; no compensatory score control plane

## Status

Accepted. This is the load-bearing V1 lesson.

## Context

V1 blended weighted dimensions with whole-profile semantic similarity. Wrong-function candidates could rank as worth reviewing. Assessability fixes still lived inside an average.

## Decision

Must-have failures and function incompatibility cannot be rescued by other positives or by embeddings. Ranking, if any, happens inside lanes after eligibility. Product schema has no `finalScore`.

## Consequences

Eval fixtures must include cross-function cases. UI copy explains requirement states, not a 0–100.
