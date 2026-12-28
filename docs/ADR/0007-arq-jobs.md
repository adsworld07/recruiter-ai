# ADR 0007 — ARQ + Redis for background jobs

## Status

Accepted. Temporal (or equivalent) is a later option.

## Context

The Twin must survive process death, retries, and duplicate events. Celery is heavier. Temporal is excellent for long-running workflows but is extra operational cost before we have screening/scheduling sagas.

## Decision

Redis + ARQ for TwinRuns. Domain events in Postgres (`domain_events`) so a Redis flush cannot lose “candidate created.” Worker claims events.

## Consequences

Wakeup/delay via ARQ. If we add multi-step interview coordination, revisit Temporal without rewriting the Twin loop — only the job runner.
