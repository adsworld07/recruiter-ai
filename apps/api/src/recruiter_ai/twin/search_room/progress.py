"""What the Twin is doing while it answers (chat audit 1.3).

The stream used to compute the whole answer and only then send it, so a
recruiter watched an empty reply for the full time. The engine calls
`report("Reading 214 candidates' evaluations…")` where work starts; the stream
route forwards each report as a `message.progress` event. Outside a stream
(the JSON chat route, tests) nothing listens and `report` does nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar

_listener: ContextVar[Callable[[str], None] | None] = ContextVar("twin_progress_listener", default=None)


def listen(callback: Callable[[str], None] | None):
    """Set the listener for the current context; returns a reset token."""
    return _listener.set(callback)


def stop(token) -> None:
    _listener.reset(token)


def report(text: str) -> None:
    callback = _listener.get()
    if callback is not None:
        try:
            callback(text)
        except Exception:  # progress is a courtesy; it never breaks an answer
            pass
