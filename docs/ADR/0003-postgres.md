# ADR 0003 — PostgreSQL as source of truth

## Status

Accepted.

## Context

The domain is relational (goal → requirements → evidence → judgments → decisions).

## Decision

PostgreSQL 16 is the system of record. pgvector in the same database when retrieval is needed. No dedicated vector DB until retrieval scale demands it.

## Consequences

Alembic migrations are mandatory. JSONB used for snapshots (TwinRun steps, requirement_states), not as a second untyped database.
