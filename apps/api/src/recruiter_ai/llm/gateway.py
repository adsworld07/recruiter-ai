from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.config import load_model_config
from recruiter_ai.llm.envelope import to_provider_messages
from recruiter_ai.llm.schemas import (
    TASK_RESPONSE_MODELS,
    EnvelopeMessage,
    LLMTask,
    LLMTraceMeta,
    LLMUsage,
    ModelConfig,
)

T = TypeVar("T", bound=BaseModel)


class ProviderError(Exception):
    """Worded by Recruiter AI, never with the model's reply or the prompt in it, so
    the message may be logged and stored (F25). Use `error_kind` for the cause."""

    log_safe = True


def error_kind(exc: BaseException | None) -> str:
    """What sort of error a provider raised, without its text: "ClientError 400 INVALID_ARGUMENT"."""
    if exc is None:
        return "no answer"
    status = getattr(exc, "status", None)
    return " ".join(str(x) for x in (type(exc).__name__, _status_code(exc), status if isinstance(status, str) else None) if x)


def _what_was_wrong(exc: ValidationError) -> str:
    """Which fields failed and how, never the values (F25)."""
    errors = exc.errors(include_input=False, include_url=False, include_context=False)
    return "; ".join(f"{'.'.join(map(str, e['loc'])) or 'reply'}: {e['type']}" for e in errors[:5])


# F14: a malformed reply is asked for once more before the call fails.
ANSWERS_PER_CALL = 2


class TransientProviderError(ProviderError):
    """The provider failed in a way that is worth retrying later (G-09):
    throttling (429), overload/unavailable (5xx), or a timeout."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class DailyLimitReached(ProviderError):
    """The workspace has used its model calls for the current UTC day.

    Not transient in the retry sense: retrying before `resets_at` cannot
    succeed. Jobs wait until the reset; HTTP callers get 429.
    """

    def __init__(self, limit: int, resets_at: "datetime", scope: str = "organization") -> None:
        who = {"total": "Recruiter AI reached its overall", "public_job": "A public job reached its"}.get(scope, "Workspace reached its")
        super().__init__(f"{who} daily limit of {limit} AI calls; resets at {resets_at.isoformat()}")
        self.limit = limit
        self.resets_at = resets_at
        # "organization": this workspace's share; "total": every workspace together;
        # "public_job": the people who applied through one public job page.
        self.scope = scope


def find_daily_limit(exc: BaseException | None) -> "DailyLimitReached | None":
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, DailyLimitReached):
            return exc
        exc = exc.__cause__ or exc.__context__
    return None


TRANSIENT_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})


def _status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def is_transient_error(exc: BaseException) -> bool:
    """Classify by exception TYPE and status code, never by message text (G-09)."""
    import asyncio

    import httpx

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, TransientProviderError):
            return True
        if isinstance(current, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException, httpx.NetworkError)):
            return True
        code = _status_code(current)
        if code in TRANSIENT_STATUS_CODES:
            return True
        current = current.__cause__
    return False


class LLMProvider(Protocol):
    name: str

    async def complete_json(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        schema_name: str,
    ) -> str: ...


class ProviderReply(BaseModel):
    """What a provider may return instead of bare text (T14): usage and the
    model the provider reports as having answered."""

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    model_reported: str | None = None


class StructuredLLMResult(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    task: LLMTask
    output: BaseModel
    trace: LLMTraceMeta
    usage: LLMUsage = LLMUsage()


def input_hash(system: str, messages: list[dict[str, str]]) -> str:
    blob = json.dumps({"system": system, "messages": messages}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


# G-35: no model call may hang a request or a job stage indefinitely.
DEFAULT_CALL_TIMEOUT_SECONDS = 90.0


class LLMGateway:
    def __init__(
        self,
        *,
        config: ModelConfig,
        providers: dict[str, LLMProvider],
        call_timeout_seconds: float = DEFAULT_CALL_TIMEOUT_SECONDS,
        recorder: Any = None,
        daily_limit: int | None = None,
        total_daily_limit: int | None = None,
        public_job_daily_limit: int | None = None,
    ) -> None:
        self.config = config
        self.providers = providers
        self.call_timeout_seconds = call_timeout_seconds
        self.recorder = recorder  # T14: llm/calls.LLMCallRecorder, or None
        self.daily_limit = daily_limit  # model calls per organization per UTC day
        self.total_daily_limit = total_daily_limit  # model calls across all organizations per UTC day
        self.public_job_daily_limit = public_job_daily_limit  # about applicants of one public job page

    async def complete_structured(
        self,
        *,
        task: LLMTask,
        messages: list[EnvelopeMessage],
        response_model: type[T] | None = None,
    ) -> StructuredLLMResult:
        model = response_model or TASK_RESPONSE_MODELS[task]
        assignment = self.config.for_task(task)
        provider = self.providers.get(assignment.provider)
        if provider is None:
            raise ProviderError(f"Provider {assignment.provider} is not configured")
        system, chat = to_provider_messages(messages)
        schema = model.model_json_schema()
        import asyncio
        import time

        digest = input_hash(system, chat)
        started = time.monotonic()
        call: dict[str, Any] = {
            "task": task.value,
            "output_schema": model.__name__,
            "input_hash": digest,
            "provider": assignment.provider,
            "model": assignment.model,
            "model_config_version": self.config.version,
        }

        async def _record(status: str, error: BaseException | None = None, reply: ProviderReply | None = None) -> None:
            from recruiter_ai.llm import observe

            observe.report({
                "task": task.value, "schema": model.__name__, "status": status,
                "latency_ms": int((time.monotonic() - started) * 1000),
            })
            if self.recorder is None:
                return
            from recruiter_ai.llm.prompt_version import PROMPT_VERSION

            await self.recorder.record({
                **call,
                "prompt_version": PROMPT_VERSION,
                "status": status,
                "error_type": type(error).__name__ if error else None,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "input_tokens": reply.input_tokens if reply else None,
                "output_tokens": reply.output_tokens if reply else None,
                "model_reported": reply.model_reported if reply else None,
            })

        for ask in range(1, ANSWERS_PER_CALL + 1):
            started = time.monotonic()
            if self.recorder is not None and (self.daily_limit or self.total_daily_limit or self.public_job_daily_limit):
                # Counted from the call ledger, so it holds across API and worker
                # processes. Raises DailyLimitReached before any provider call.
                await self.recorder.ensure_within_daily_limit(
                    self.daily_limit, self.total_daily_limit, self.public_job_daily_limit)

            try:
                raw = await asyncio.wait_for(
                    provider.complete_json(
                        model=assignment.model,
                        system=system,
                        messages=chat,
                        json_schema=schema,
                        schema_name=model.__name__,
                    ),
                    timeout=self.call_timeout_seconds,
                )
            except asyncio.TimeoutError as exc:
                await _record("timeout", exc)
                # Transient: the job runner retries with backoff; HTTP callers get 503.
                raise TransientProviderError(
                    f"{assignment.provider} did not respond within {self.call_timeout_seconds:.0f} s"
                ) from exc
            except Exception as exc:
                await _record("provider_error", exc)
                raise
            reply = raw if isinstance(raw, ProviderReply) else ProviderReply(text=raw)
            try:
                parsed = model.model_validate_json(reply.text)
                break
            except ValidationError as exc:
                await _record("invalid_output", exc, reply)
                if ask == ANSWERS_PER_CALL:
                    raise ProviderError(f"Structured output failed schema validation: {_what_was_wrong(exc)}") from None
        await _record("ok", None, reply)
        return StructuredLLMResult(
            task=task,
            output=parsed,
            trace=LLMTraceMeta(
                task=task,
                model_config_version=self.config.version,
                provider=assignment.provider,
                model=assignment.model,
                input_hash=digest,
                output_schema=model.__name__,
            ),
            usage=LLMUsage(input_tokens=reply.input_tokens, output_tokens=reply.output_tokens),
        )


def build_gateway(
    settings: Settings,
    providers: dict[str, LLMProvider] | None = None,
    *,
    session_factory: Any = None,
) -> LLMGateway:
    """`session_factory` enables per-call recording (T14)."""
    from recruiter_ai.llm.providers.anthropic import AnthropicProvider
    from recruiter_ai.llm.providers.gemini import GeminiProvider
    from recruiter_ai.llm.providers.openai import OpenAIProvider

    resolved: dict[str, LLMProvider] = dict(providers or {})
    if "gemini" not in resolved:
        resolved["gemini"] = GeminiProvider(settings)
    if "anthropic" not in resolved:
        resolved["anthropic"] = AnthropicProvider(settings)
    if "openai" not in resolved:
        resolved["openai"] = OpenAIProvider(settings)
    return LLMGateway(
        config=load_model_config(settings),
        providers=resolved,
        call_timeout_seconds=float(getattr(settings, "llm_call_timeout_seconds", DEFAULT_CALL_TIMEOUT_SECONDS)),
        recorder=_recorder(session_factory),
        daily_limit=int(getattr(settings, "llm_daily_calls_per_organization", 0) or 0) or None,
        total_daily_limit=int(getattr(settings, "llm_daily_calls_total", 0) or 0) or None,
        public_job_daily_limit=int(getattr(settings, "llm_daily_calls_per_public_job", 0) or 0) or None,
    )


def _recorder(session_factory: Any):
    if session_factory is None:
        return None
    from recruiter_ai.llm.calls import LLMCallRecorder

    return LLMCallRecorder(session_factory)
