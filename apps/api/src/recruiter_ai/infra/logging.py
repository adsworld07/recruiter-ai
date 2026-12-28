"""Logging for the API and the worker.

In production a logged exception shows its type, where it happened and what
caused it, but not its message (CTO review F25). Messages quote what they choke
on: a model's reply, the values of a database write. That is resume text, and
logs outlive an erasure. Errors Recruiter AI words itself may be marked `log_safe`.
"""

from __future__ import annotations

import logging
import sys
import traceback
from typing import Any

import structlog

# These print through handlers of their own; theirs are removed so that
# everything goes through the one below.
_OWN_HANDLERS = ("uvicorn", "uvicorn.error", "uvicorn.access", "arq", "arq.worker", "arq.jobs")


def safe_text(exc: BaseException) -> str:
    """The error's type, and its message only when Recruiter AI wrote it."""
    name = type(exc).__name__
    return f"{name}: {exc}" if getattr(exc, "log_safe", False) else name


def describe(exc: BaseException) -> str:
    """The error, what caused it, and the lines of code it passed through."""
    parts, seen, current = [], set(), exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        frames = "".join(
            f'\n  File "{f.filename}", line {f.lineno}, in {f.name}' for f in traceback.extract_tb(current.__traceback__))
        parts.append(safe_text(current) + frames)
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    return "\ncaused by ".join(parts)


class _NoQuotes(logging.Filter):
    """An exception given as an argument ("%s failed: %s") is shown as its type."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and any(isinstance(a, BaseException) for a in record.args):
            record.args = tuple(safe_text(a) if isinstance(a, BaseException) else a for a in record.args)
        return True


def _exceptions_without_messages(_logger: Any, _method: str, event: dict[str, Any]) -> dict[str, Any]:
    info = event.pop("exc_info", None)
    if info is True:
        info = sys.exc_info()
    exc = info[1] if isinstance(info, tuple) else info
    if isinstance(exc, BaseException):
        event["exception"] = describe(exc)
    for key, value in event.items():
        if isinstance(value, BaseException):
            event[key] = safe_text(value)
    return event


def configure_logging(env: str) -> None:
    production = env == "production"
    shared: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        _exceptions_without_messages if production else structlog.processors.format_exc_info,
    ]
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer() if production else structlog.dev.ConsoleRenderer())

    structlog.configure(
        processors=[
            *shared,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    if production:
        handler.addFilter(_NoQuotes())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    if production:
        for name in _OWN_HANDLERS:
            own = logging.getLogger(name)
            own.handlers.clear()
            own.propagate = True
