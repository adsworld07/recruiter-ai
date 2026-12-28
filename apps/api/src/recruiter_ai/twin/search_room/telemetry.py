"""What happened in one chat turn (chat audit 2.3).

For every turn: how the question was understood (`route`), the intent it was
answered as, every model call it made, every piece of model prose that was
checked and whether it was shown (and why not), whether the answer was a
clarification or a fallback, and the latency. Stored on the reply
(`twin_messages.tool_calls -> 'turn'`) and logged as one `search_room.turn`
line. It never holds the question, a name or any resume text: the message row
already has the question, and erasure need not know this record exists.

Routes, in the order the engine tries them:
  protected     a question about a protected characteristic, declined (2.1)
  journey       the hiring record after shortlisting (D26), deterministic
  followup      kept the previous answer's subject (1.1)
  pool_reader   "who has X / how many have X", read deterministically (0.2)
  keyword       the keyword classifier
  model         the model classifier
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from recruiter_ai.llm import observe

ROUTES = ("protected", "journey", "followup", "pool_filter", "pool_reader", "keyword", "model")


@dataclass
class Turn:
    route: str | None = None
    intent: str | None = None
    llm_calls: list[dict[str, Any]] = field(default_factory=list)
    prose: list[dict[str, Any]] = field(default_factory=list)
    classifier_failed: bool = False
    clarification: bool = False
    fallback: bool = False
    error: str | None = None
    latency_ms: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "route": self.route,
            "intent": self.intent,
            "llm_calls": len(self.llm_calls),
            "llm_failed_calls": sum(1 for c in self.llm_calls if c.get("status") != "ok"),
            "llm_ms": sum(int(c.get("latency_ms") or 0) for c in self.llm_calls),
            "llm_tasks": [c.get("schema") for c in self.llm_calls],
            "prose_checked": len(self.prose),
            "prose_dropped": [p for p in self.prose if not p["kept"]],
            "classifier_failed": self.classifier_failed,
            "clarification": self.clarification,
            "fallback": self.fallback,
            "error": self.error,
            "latency_ms": self.latency_ms,
        }


_turn: ContextVar[Turn | None] = ContextVar("twin_chat_turn", default=None)


def current() -> Turn | None:
    return _turn.get()


def begin() -> tuple[Turn, Any, Any]:
    turn = Turn()
    return turn, _turn.set(turn), observe.collect_into(turn.llm_calls)


def end(tokens: tuple[Any, Any]) -> None:
    turn_token, sink_token = tokens
    observe.stop(sink_token)
    _turn.reset(turn_token)


def route(name: str) -> None:
    """The first route that took the question wins (a follow-up re-enters the engine)."""
    turn = _turn.get()
    if turn is not None and turn.route is None:
        turn.route = name


def prose(where: str, kept: bool, reason: str | None = None) -> None:
    """Model prose was checked at `where`; `reason` says why it was not shown."""
    turn = _turn.get()
    if turn is not None:
        turn.prose.append({"where": where, "kept": kept, **({} if kept else {"reason": reason or "unspecified"})})


def classifier_failed() -> None:
    turn = _turn.get()
    if turn is not None:
        turn.classifier_failed = True


def finish(turn: Turn, response: Any) -> dict[str, Any]:
    """Fill in what only the finished answer can say."""
    turn.intent = response.intent
    turn.latency_ms = response.latency_ms
    turn.clarification = response.intent == "clarification"
    errors = [c for c in (response.tool_calls or []) if isinstance(c, str) and c.startswith("error:")]
    turn.error = errors[0].removeprefix("error:") if errors else None
    turn.fallback = response.intent == "error" or turn.classifier_failed
    return turn.as_dict()
