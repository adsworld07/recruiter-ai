# ADR 0002 — Python / FastAPI

## Status

Accepted.

## Context

The hard parts are structured model output, evaluation and document reading, where Python's libraries are strongest.

## Decision

The backend is Python 3.12 with FastAPI, Pydantic v2 and async SQLAlchemy 2. The web app is Next.js and TypeScript in `apps/web`.

## Consequences

Two languages in one repository. The HTTP API is the contract between them.
