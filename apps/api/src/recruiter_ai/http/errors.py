from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from recruiter_ai.domain.repositories import DomainError
from recruiter_ai.llm.gateway import DailyLimitReached, ProviderError, TransientProviderError

logger = structlog.get_logger(__name__)


def _validation_message(errors: list[dict]) -> str:
    """Name the fields that were wrong, never echoing submitted values."""
    parts = []
    for e in errors[:3]:
        loc = [str(x) for x in (e.get("loc") or ()) if x not in ("body", "query", "path")]
        field = ".".join(loc) or "request"
        parts.append(f"{field}: {e.get('msg', 'invalid')}")
    return "Invalid request" + (f" ({'; '.join(parts)})" if parts else "")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code, message = "http_error", "Request failed"
        if isinstance(exc.detail, str):
            message = exc.detail
        elif isinstance(exc.detail, dict):
            # Some routes raise {"error": {"code", "message"}} or {"code", "message"}.
            inner = exc.detail.get("error", exc.detail)
            if isinstance(inner, dict):
                code = str(inner.get("code") or code)
                message = str(inner.get("message") or message)
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": message}},
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        content_type = request.headers.get("content-type", "")
        if content_type.startswith("multipart/form-data") and any(
            e.get("type") == "missing" and (e.get("loc") or ("",))[0] == "body" for e in errors
        ):
            # Usually a body cut off in transit (a proxy limit or a dropped
            # connection), or a form sent without its file.
            return JSONResponse(
                status_code=400,
                content={"error": {
                    "code": "upload_incomplete",
                    "message": "The upload arrived incomplete or without a file. Try again, or upload fewer files at once.",
                }},
            )
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_error", "message": _validation_message(errors)}},
        )

    @app.exception_handler(ValidationError)
    async def pydantic_error(_request: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_error", "message": _validation_message(exc.errors())}},
        )

    @app.exception_handler(DailyLimitReached)
    async def daily_limit(request: Request, exc: DailyLimitReached) -> JSONResponse:
        from datetime import UTC, datetime

        seconds = max(60, int((exc.resets_at - datetime.now(UTC)).total_seconds()))
        logger.warning("daily_ai_limit_reached", path=request.url.path, limit=exc.limit, scope=exc.scope)
        who = "Recruiter AI has" if exc.scope == "total" else "Your workspace has"
        return JSONResponse(
            status_code=429,
            content={
                "error": {
                    "code": "daily_ai_limit_reached",
                    "message": (
                        f"{who} reached today's AI limit. It resets at "
                        f"{exc.resets_at.strftime('%H:%M UTC')}; candidates you have added "
                        "will be read automatically then."
                    ),
                }
            },
            headers={"Retry-After": str(seconds)},
        )

    @app.exception_handler(TransientProviderError)
    async def provider_busy(request: Request, exc: TransientProviderError) -> JSONResponse:
        # G-35: a slow or throttled AI provider is a temporary condition the
        # user can act on ("try again"), not an internal error.
        logger.warning("provider_unavailable", path=request.url.path, detail=str(exc))
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "ai_temporarily_unavailable",
                    "message": "The AI service is busy or slow right now. Please try again in a moment.",
                }
            },
            headers={"Retry-After": "30"},
        )

    @app.exception_handler(ProviderError)
    async def provider_failed(request: Request, exc: ProviderError) -> JSONResponse:
        # The AI provider refused the call (a rejected key, an unsupported
        # model) or answered unusably. Retrying rarely helps, so say what
        # failed; the provider's own words go only to the server log (G-06).
        correlation_id = uuid4().hex
        logger.error(
            "provider_failed",
            correlation_id=correlation_id,
            method=request.method,
            path=request.url.path,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=502,
            content={
                "error": {
                    "code": "ai_request_failed",
                    "message": (
                        "The AI service couldn't complete this request. If it keeps happening, "
                        "Recruiter AI's connection to the AI service needs checking."
                    ),
                    "correlation_id": correlation_id,
                }
            },
            headers={"X-Correlation-ID": correlation_id},
        )

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # G-06: never return exception text or tracebacks to the caller. The
        # full detail goes to the server log under a correlation ID that the
        # caller can quote to support.
        correlation_id = uuid4().hex
        logger.error(
            "unhandled_exception",
            correlation_id=correlation_id,
            method=request.method,
            path=request.url.path,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "Something went wrong on our side. Try again in a moment.",
                    "correlation_id": correlation_id,
                }
            },
            headers={"X-Correlation-ID": correlation_id},
        )
