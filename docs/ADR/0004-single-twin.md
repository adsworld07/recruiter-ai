# ADR 0004 — Single Recruiter Twin, not a swarm of agents

## Status

Accepted.

## Context

Multi-agent product personalities (Resume Agent, Email Agent, …) create conflicting UX and split accountability. The spec requires one Twin with internal capabilities.

## Decision

One Recruiter Twin runtime. Investigation, reasoning, planning are modules. Recruiter-facing language is always “the Twin.”

## Consequences

Internal specialists may exist as functions. They do not get routes, brands, or inboxes.
