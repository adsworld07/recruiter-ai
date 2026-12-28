"""Who is watching model calls in the current context (chat audit 2.3).

The gateway reports every call it finishes (status, latency, task) to the
sink set here, if any. The call ledger (`llm/calls.py`) is the durable record;
this is the per-request view, e.g. "how many model calls did this chat turn
make". Nothing is collected unless a caller sets a sink.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

_sink: ContextVar[list[dict[str, Any]] | None] = ContextVar("llm_call_sink", default=None)


def collect_into(sink: list[dict[str, Any]] | None):
    """Collect calls made in the current context into `sink`; returns a reset token."""
    return _sink.set(sink)


def stop(token) -> None:
    _sink.reset(token)


def report(call: dict[str, Any]) -> None:
    sink = _sink.get()
    if sink is not None:
        sink.append(call)
