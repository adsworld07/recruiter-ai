# ADR 0010 — Verbatim evidence with deterministic verification

## Status

Accepted.

## Context

V1’s useful idea was span verification; its failure was compensatory scoring and unreachable evidence. Generic qualitative taxonomies and regex “signals” taught the wrong lesson.

## Decision

LLM proposes quotes. Verifier requires the quote in the source. Unverified quotes cannot support `supported`. Adjacent is a first-class state.

## Consequences

Parsers must preserve text the verifier will see (character-faithful extraction). OCR/image resumes may be `not_assessable` rather than invented.
