# ADR 0009 — Do not flag-gate intelligence

## Status

Accepted.

## Context

Intelligence that can be turned off will be off. An evidence engine behind a flag is built, tested and never reached.

## Decision

The evidence and eligibility paths have no product feature flags. Operational switches may pause workers only.

## Consequences

No shadow scoring and no second kind of recommendation. Incomplete features stay unshipped, not flagged.
