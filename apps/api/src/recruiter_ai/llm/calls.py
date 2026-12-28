"""Per-call recording for the LLM gateway (T14).

The gateway records every call, successful or not, through an optional
recorder. Attribution (organization, application, run, job) comes from a
context variable set by the caller: the job runner sets it per job, the HTTP
layer sets the organization once the principal is known.

Recording never breaks a model call: a failure to record is logged and
dropped.
"""

from __future__ import annotations

import logging
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

_SCOPE: ContextVar[dict[str, UUID | None] | None] = ContextVar("recruiter_ai_llm_call_scope", default=None)
_FIELDS = ("organization_id", "application_id", "twin_run_id", "processing_job_id", "public_role_id")


# `public_role_id`: the role, when the person applied through its public page. It
# is what the per-job cap counts by (F7); the application already records it, so
# it is not stored on the call.


def set_llm_scope(**fields: UUID | None) -> None:
    """Merge attribution into the current context (unknown keys are ignored)."""
    current = dict(_SCOPE.get() or {})
    current.update({k: v for k, v in fields.items() if k in _FIELDS})
    _SCOPE.set(current)


def current_llm_scope() -> dict[str, UUID | None]:
    return dict(_SCOPE.get() or {})


def next_utc_midnight(now: datetime) -> datetime:
    return datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=1)


class LLMCallRecorder:
    def __init__(self, session_factory: Any) -> None:
        self._session_factory = session_factory

    async def calls_today(self, organization_id: UUID | None, now: datetime | None = None) -> int:
        """Calls since UTC midnight for one organization, or for everyone
        (organization_id=None: the overall ceiling)."""
        from sqlalchemy import func, select

        from recruiter_ai.domain.models.llm_call import LLMCall

        now = now or datetime.now(UTC)
        start = next_utc_midnight(now) - timedelta(days=1)
        stmt = select(func.count(LLMCall.id)).where(LLMCall.created_at >= start)
        if organization_id is not None:
            stmt = stmt.where(LLMCall.organization_id == organization_id)
        async with self._session_factory() as session:
            return int(
                (
                    await session.execute(stmt)
                ).scalar()
                or 0
            )

    async def public_job_calls_today(self, role_id: UUID, now: datetime | None = None) -> int:
        """Calls since UTC midnight about people who applied through one role's public page."""
        from sqlalchemy import func, select

        from recruiter_ai.domain.enums import CandidateSource
        from recruiter_ai.domain.models.candidate import CandidateApplication
        from recruiter_ai.domain.models.llm_call import LLMCall

        start = next_utc_midnight(now or datetime.now(UTC)) - timedelta(days=1)
        async with self._session_factory() as session:
            return int(await session.scalar(
                select(func.count(LLMCall.id))
                .join(CandidateApplication, CandidateApplication.id == LLMCall.application_id)
                .where(
                    CandidateApplication.hiring_goal_id == role_id,
                    CandidateApplication.source == CandidateSource.PUBLIC_APPLICATION.value,
                    LLMCall.created_at >= start,
                )) or 0)

    async def ensure_within_daily_limit(
        self, limit: int | None, total_limit: int | None = None, public_job_limit: int | None = None,
    ) -> None:
        """Raise DailyLimitReached when the scoped organization has used its
        calls for today (`limit`), or when every workspace together has
        reached the overall ceiling (`total_limit`). Calls without an
        organization (tests, system tasks) are held only to the ceiling.
        Every attempt counts, failed ones included: they consume provider
        quota too."""
        from recruiter_ai.llm.gateway import DailyLimitReached

        org = current_llm_scope().get("organization_id")
        now = datetime.now(UTC)
        role = current_llm_scope().get("public_role_id")
        if public_job_limit and role is not None:
            try:
                used_job = await self.public_job_calls_today(role, now)
            except Exception:  # noqa: BLE001 - as below
                logger.warning("llm_daily_limit_check_failed public_role_id=%s", role, exc_info=True)
                used_job = 0
            if used_job >= public_job_limit:
                logger.warning(
                    "llm_daily_limit_reached scope=public_job role=%s used=%s limit=%s", role, used_job, public_job_limit)
                raise DailyLimitReached(public_job_limit, next_utc_midnight(now), scope="public_job")
        if limit and org is not None:
            try:
                used = await self.calls_today(org, now)
            except Exception:  # noqa: BLE001 - a ledger read failure must not stop hiring work
                logger.warning("llm_daily_limit_check_failed organization_id=%s", org, exc_info=True)
                used = 0
            if used >= limit:
                logger.warning("llm_daily_limit_reached organization_id=%s used=%s limit=%s", org, used, limit)
                raise DailyLimitReached(limit, next_utc_midnight(now))
        if total_limit:
            try:
                used_total = await self.calls_today(None, now)
            except Exception:  # noqa: BLE001 - same as above
                logger.warning("llm_daily_limit_check_failed scope=total", exc_info=True)
                return
            if used_total >= total_limit:
                logger.warning(
                    "llm_daily_limit_reached scope=total used=%s limit=%s organization_id=%s",
                    used_total, total_limit, org,
                )
                raise DailyLimitReached(total_limit, next_utc_midnight(now), scope="total")

    async def record(self, fields: dict[str, Any]) -> None:
        from recruiter_ai.domain.models.llm_call import LLMCall

        try:
            scope = {k: v for k, v in current_llm_scope().items() if k != "public_role_id"}
            async with self._session_factory() as session:
                session.add(LLMCall(**{**scope, **fields}))
                await session.commit()
        except Exception:  # noqa: BLE001 - recording must never break a model call
            logger.warning("llm_call_record_failed task=%s", fields.get("task"), exc_info=True)
