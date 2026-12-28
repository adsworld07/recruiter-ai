# ADR 0001 — Modular monolith

## Status

Accepted for V2 start.

## Context

Recruiter AI is a Recruiter Twin with a relational domain, durable runs, and LLM calls. Premature microservices would split the Twin from the data it must see atomically.

## Decision

Ship one FastAPI modular monolith (`apps/api`) with clear internal packages (http, twin, domain, intelligence, tools, policy, events, llm, infra). Split only when an operational boundary is real (e.g. isolating LLM workers for blast radius), not for diagram aesthetics.

## Consequences

Simpler transactions (decision + evidence + TwinRun in one commit). Later extraction of a worker process is allowed; it remains the same codebase and database.
