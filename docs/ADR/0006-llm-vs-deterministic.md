# ADR 0006 — LLM proposes; deterministic system disposes

## Status

Accepted.

## Context

Side effects, tenancy, and evidence verification cannot be left to the model.

## Decision

Structured LLM for understand / extract / interpret / synthesize. Deterministic verifier for spans. Deterministic eligibility and policy. Tools execute side effects. LLM has no raw DB or network except the gateway.

## Consequences

Slightly more glue code. Replay and tests become possible. Prompt injection cannot grant tools.
