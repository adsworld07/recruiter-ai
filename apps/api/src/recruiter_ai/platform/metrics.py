"""D30: what the admin dashboard reads. Counts and account metadata only.

Nothing here returns a candidate's name, email, resume, evidence or a
judgment: Recruiter AI is the employer's processor (D5) and the operator runs the
business from aggregates. Workspace member names and emails are shown,
because they are Recruiter AI's own customers' accounts.

All periods are UTC. A "week" starts on Monday (PostgreSQL date_trunc).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.platform.pricing import PriceTable

# A workspace is "active" in a period when someone in it did hiring work:
# created a role, added or received a candidate, or the Twin worked for it
# (every model call is attributed to its workspace).
_ACTIVITY_SQL = """
    SELECT organization_id, created_at FROM hiring_goals
    UNION ALL SELECT organization_id, created_at FROM candidate_applications
    UNION ALL SELECT organization_id, created_at FROM llm_calls WHERE organization_id IS NOT NULL
"""


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def _scalar(db: AsyncSession, sql: str, **params: Any) -> int:
    value = (await db.execute(text(sql), params)).scalar_one()
    return int(value or 0)


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ── Overview ──────────────────────────────────────────────────────────────


async def overview(db: AsyncSession, *, daily_ceiling: int, prices: PriceTable) -> dict[str, Any]:
    now = _utc_now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    d7, d30 = now - timedelta(days=7), now - timedelta(days=30)
    month = day.replace(day=1)

    workspaces_total = await _scalar(db, "SELECT count(*) FROM organizations")
    workspaces_suspended = await _scalar(db, "SELECT count(*) FROM organizations WHERE suspended_at IS NOT NULL")
    active_7 = await _scalar(
        db, f"SELECT count(DISTINCT organization_id) FROM ({_ACTIVITY_SQL}) a WHERE created_at >= :since", since=d7
    )
    active_30 = await _scalar(
        db, f"SELECT count(DISTINCT organization_id) FROM ({_ACTIVITY_SQL}) a WHERE created_at >= :since", since=d30
    )
    new_workspaces_30 = await _scalar(db, "SELECT count(*) FROM organizations WHERE created_at >= :s", s=d30)
    users_total = await _scalar(db, "SELECT count(*) FROM users")
    new_users_30 = await _scalar(db, "SELECT count(*) FROM users WHERE created_at >= :s", s=d30)
    candidates_7 = await _scalar(db, "SELECT count(*) FROM candidate_applications WHERE created_at >= :s", s=d7)
    roles_live = await _scalar(db, "SELECT count(*) FROM hiring_goals WHERE status = 'published'")
    open_issues = await _scalar(db, "SELECT count(*) FROM pilot_feedback WHERE status <> 'resolved'")
    failed_24h = await _scalar(
        db,
        "SELECT count(*) FROM candidate_processing_jobs WHERE status = 'failed' AND updated_at >= :s",
        s=now - timedelta(hours=24),
    )
    calls_today = await _scalar(db, "SELECT count(*) FROM llm_calls WHERE created_at >= :s", s=day)

    ai_month = await ai_cost(db, prices, since=month)
    return {
        "as_of": now.isoformat(),
        "workspaces": {
            "total": workspaces_total,
            "active_7d": active_7,
            "active_30d": active_30,
            "new_30d": new_workspaces_30,
            "suspended": workspaces_suspended,
        },
        "people": {"total": users_total, "new_30d": new_users_30},
        "hiring": {"candidates_7d": candidates_7, "roles_live": roles_live},
        "issues": {"open": open_issues, "processing_failures_24h": failed_24h},
        "ai": {
            "calls_today": calls_today,
            "daily_ceiling": daily_ceiling,
            "cost_month_usd": ai_month["cost_usd"],
            "unpriced_calls_month": ai_month["unpriced_calls"],
        },
    }


# ── Growth ────────────────────────────────────────────────────────────────


async def _weekly_counts(db: AsyncSession, sql: str, since: datetime) -> dict[date, int]:
    rows = (await db.execute(text(sql), {"since": since})).all()
    return {row[0].date() if isinstance(row[0], datetime) else row[0]: int(row[1]) for row in rows}


async def growth(db: AsyncSession, *, weeks: int = 12) -> dict[str, Any]:
    weeks = max(1, min(weeks, 52))
    today = _utc_now().date()
    first = _week_start(today) - timedelta(weeks=weeks - 1)
    since = datetime(first.year, first.month, first.day, tzinfo=UTC)

    def per_week(table: str, extra: str = "") -> str:
        return (
            f"SELECT date_trunc('week', created_at AT TIME ZONE 'UTC')::date AS w, count(*) "
            f"FROM {table} WHERE created_at >= :since {extra} GROUP BY 1"
        )

    series = {
        "new_workspaces": await _weekly_counts(db, per_week("organizations"), since),
        "new_people": await _weekly_counts(db, per_week("users"), since),
        "roles_created": await _weekly_counts(db, per_week("hiring_goals"), since),
        "candidates_added": await _weekly_counts(db, per_week("candidate_applications"), since),
        "interviews_scheduled": await _weekly_counts(
            db, per_week("interviews", "AND status IN ('confirmed','completed')"), since
        ),
        "active_workspaces": await _weekly_counts(
            db,
            f"SELECT date_trunc('week', created_at AT TIME ZONE 'UTC')::date AS w, count(DISTINCT organization_id) "
            f"FROM ({_ACTIVITY_SQL}) a WHERE created_at >= :since GROUP BY 1",
            since,
        ),
    }
    rows = []
    for i in range(weeks):
        week = first + timedelta(weeks=i)
        rows.append({"week_start": week.isoformat(), **{name: counts.get(week, 0) for name, counts in series.items()}})

    totals_before = {
        "workspaces": await _scalar(db, "SELECT count(*) FROM organizations WHERE created_at < :since", since=since),
        "people": await _scalar(db, "SELECT count(*) FROM users WHERE created_at < :since", since=since),
    }
    # Running totals, so the dashboard can show the size of the business, not only its pace.
    running_ws, running_people = totals_before["workspaces"], totals_before["people"]
    for row in rows:
        running_ws += row["new_workspaces"]
        running_people += row["new_people"]
        row["total_workspaces"] = running_ws
        row["total_people"] = running_people
    return {"weeks": rows}


# ── Workspaces ────────────────────────────────────────────────────────────


_WORKSPACE_SQL = """
SELECT o.id, o.name, o.created_at, o.suspended_at, o.suspended_reason, o.account_status,
       o.account_note,
       (SELECT count(*) FROM memberships m WHERE m.organization_id = o.id) AS members,
       (SELECT count(*) FROM hiring_goals g WHERE g.organization_id = o.id) AS roles,
       (SELECT count(*) FROM hiring_goals g WHERE g.organization_id = o.id AND g.status = 'published') AS roles_live,
       (SELECT count(*) FROM candidate_applications a WHERE a.organization_id = o.id) AS candidates,
       (SELECT count(*) FROM candidate_applications a WHERE a.organization_id = o.id AND a.created_at >= :d30)
           AS candidates_30d,
       (SELECT count(*) FROM llm_calls c WHERE c.organization_id = o.id AND c.created_at >= :d30) AS ai_calls_30d,
       (SELECT count(*) FROM pilot_feedback f WHERE f.organization_id = o.id AND f.status <> 'resolved')
           AS open_issues,
       (SELECT max(created_at) FROM ({activity}) act WHERE act.organization_id = o.id) AS last_active_at
FROM organizations o
{where}
ORDER BY o.created_at DESC
LIMIT :limit
"""


def _workspace_row(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "name": row.name,
        "created_at": row.created_at.isoformat(),
        "suspended_at": row.suspended_at.isoformat() if row.suspended_at else None,
        "suspended_reason": row.suspended_reason,
        "account_status": row.account_status,
        "account_note": row.account_note,
        "members": int(row.members),
        "roles": int(row.roles),
        "roles_live": int(row.roles_live),
        "candidates": int(row.candidates),
        "candidates_30d": int(row.candidates_30d),
        "ai_calls_30d": int(row.ai_calls_30d),
        "open_issues": int(row.open_issues),
        "last_active_at": row.last_active_at.isoformat() if row.last_active_at else None,
    }


async def list_workspaces(db: AsyncSession, *, query: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"d30": _utc_now() - timedelta(days=30), "limit": max(1, min(limit, 500))}
    where = ""
    if query and query.strip():
        # By workspace name or by a member's email.
        where = (
            "WHERE o.name ILIKE :q OR EXISTS (SELECT 1 FROM memberships m JOIN users u ON u.id = m.user_id "
            "WHERE m.organization_id = o.id AND u.email ILIKE :q)"
        )
        params["q"] = f"%{query.strip()}%"
    sql = _WORKSPACE_SQL.format(activity=_ACTIVITY_SQL, where=where)
    return [_workspace_row(r) for r in (await db.execute(text(sql), params)).all()]


async def workspace_detail(db: AsyncSession, organization_id: UUID, *, prices: PriceTable) -> dict[str, Any] | None:
    params = {"d30": _utc_now() - timedelta(days=30), "limit": 1, "org": organization_id}
    sql = _WORKSPACE_SQL.format(activity=_ACTIVITY_SQL, where="WHERE o.id = :org")
    row = (await db.execute(text(sql), params)).first()
    if row is None:
        return None
    detail = _workspace_row(row)
    members = (
        await db.execute(
            text(
                """
                SELECT u.id, u.email, u.name, u.created_at, u.email_verified_at, u.suspended_at, u.platform_role,
                       m.role,
                       (SELECT max(s.created_at) FROM sessions s WHERE s.user_id = u.id) AS last_sign_in_at
                FROM memberships m JOIN users u ON u.id = m.user_id
                WHERE m.organization_id = :org ORDER BY u.created_at
                """
            ),
            {"org": organization_id},
        )
    ).all()
    detail["people"] = [
        {
            "user_id": str(m.id),
            "email": m.email,
            "name": m.name,
            "role": m.role,
            "joined_at": m.created_at.isoformat(),
            "email_verified": m.email_verified_at is not None,
            "suspended_at": m.suspended_at.isoformat() if m.suspended_at else None,
            "platform_role": m.platform_role,
            "last_sign_in_at": m.last_sign_in_at.isoformat() if m.last_sign_in_at else None,
        }
        for m in members
    ]
    roles = (
        await db.execute(
            text("SELECT status, count(*) FROM hiring_goals WHERE organization_id = :org GROUP BY status"),
            {"org": organization_id},
        )
    ).all()
    detail["roles_by_status"] = {r[0]: int(r[1]) for r in roles}
    detail["emails_to_candidates"] = {
        r[0]: int(r[1])
        for r in (
            await db.execute(
                text("SELECT status, count(*) FROM candidate_messages WHERE organization_id = :org GROUP BY status"),
                {"org": organization_id},
            )
        ).all()
    }
    detail["ai_30d"] = await ai_cost(db, prices, since=_utc_now() - timedelta(days=30), organization_id=organization_id)
    return detail


# ── Operations ────────────────────────────────────────────────────────────


def _percentile(sorted_values: list[int], p: float) -> int | None:
    if not sorted_values:
        return None
    k = min(len(sorted_values) - 1, max(0, round(p * (len(sorted_values) - 1))))
    return sorted_values[k]


async def operations(db: AsyncSession, *, daily_ceiling: int, per_workspace_limit: int) -> dict[str, Any]:
    now = _utc_now()
    since = now - timedelta(hours=24)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)

    status_rows = (
        await db.execute(text("SELECT status, count(*) FROM llm_calls WHERE created_at >= :s GROUP BY status"), {"s": since})
    ).all()
    by_status = {r[0]: int(r[1]) for r in status_rows}
    total = sum(by_status.values())
    latencies = sorted(
        int(r[0])
        for r in (
            await db.execute(text("SELECT latency_ms FROM llm_calls WHERE created_at >= :s AND status = 'ok'"), {"s": since})
        ).all()
    )
    by_model = [
        {"provider": r[0], "model": r[1], "calls": int(r[2]), "failed": int(r[3])}
        for r in (
            await db.execute(
                text(
                    "SELECT provider, model, count(*), count(*) FILTER (WHERE status <> 'ok') "
                    "FROM llm_calls WHERE created_at >= :s GROUP BY provider, model ORDER BY 3 DESC"
                ),
                {"s": since},
            )
        ).all()
    ]
    by_task = [
        {"task": r[0], "calls": int(r[1]), "failed": int(r[2]), "p50_ms": int(r[3] or 0)}
        for r in (
            await db.execute(
                text(
                    "SELECT task, count(*), count(*) FILTER (WHERE status <> 'ok'), "
                    "percentile_disc(0.5) WITHIN GROUP (ORDER BY latency_ms) "
                    "FROM llm_calls WHERE created_at >= :s GROUP BY task ORDER BY 2 DESC LIMIT 20"
                ),
                {"s": since},
            )
        ).all()
    ]
    # Workspaces closest to their own daily limit (reading waits when reached).
    near_limit = [
        {"organization_id": str(r[0]), "name": r[1], "calls_today": int(r[2])}
        for r in (
            await db.execute(
                text(
                    "SELECT c.organization_id, o.name, count(*) FROM llm_calls c "
                    "JOIN organizations o ON o.id = c.organization_id WHERE c.created_at >= :day "
                    "GROUP BY c.organization_id, o.name ORDER BY 3 DESC LIMIT 5"
                ),
                {"day": day},
            )
        ).all()
    ]
    calls_today = await _scalar(db, "SELECT count(*) FROM llm_calls WHERE created_at >= :s", s=day)

    jobs = {
        r[0]: int(r[1])
        for r in (
            await db.execute(text("SELECT status, count(*) FROM candidate_processing_jobs GROUP BY status"))
        ).all()
    }
    failed_24h = [
        {"error": r[0] or "unknown", "count": int(r[1])}
        for r in (
            await db.execute(
                text(
                    "SELECT last_error_code, count(*) FROM candidate_processing_jobs "
                    "WHERE status = 'failed' AND updated_at >= :s GROUP BY 1 ORDER BY 2 DESC"
                ),
                {"s": since},
            )
        ).all()
    ]
    oldest_queued = (
        await db.execute(text("SELECT min(created_at) FROM candidate_processing_jobs WHERE status = 'queued'"))
    ).scalar_one()
    emails = {
        r[0]: int(r[1])
        for r in (
            await db.execute(text("SELECT status, count(*) FROM candidate_messages WHERE created_at >= :s GROUP BY 1"), {"s": since})
        ).all()
    }
    screening = {
        r[0]: int(r[1])
        for r in (
            await db.execute(
                text("SELECT status, count(*) FROM investigation_communications WHERE created_at >= :s GROUP BY 1"),
                {"s": since},
            )
        ).all()
    }
    attention_open = await _scalar(db, "SELECT count(*) FROM attention_items WHERE status = 'open'")
    return {
        "as_of": now.isoformat(),
        "ai": {
            "calls_24h": total,
            "by_status_24h": by_status,
            "failure_rate_24h": round((total - by_status.get("ok", 0)) / total, 4) if total else None,
            "latency_ms_p50": _percentile(latencies, 0.5),
            "latency_ms_p95": _percentile(latencies, 0.95),
            "by_model_24h": by_model,
            "by_task_24h": by_task,
            "calls_today": calls_today,
            "daily_ceiling": daily_ceiling,
            "per_workspace_limit": per_workspace_limit,
            "busiest_workspaces_today": near_limit,
        },
        "processing": {
            "jobs_by_status": jobs,
            "failures_24h": failed_24h,
            "oldest_queued_at": oldest_queued.isoformat() if oldest_queued else None,
        },
        "email": {"candidate_messages_24h": emails, "screening_emails_24h": screening},
        "attention_open": attention_open,
    }


# ── AI cost ─────────────────────────────────────────────────────────────────


async def ai_cost(
    db: AsyncSession,
    prices: PriceTable,
    *,
    since: datetime,
    until: datetime | None = None,
    organization_id: UUID | None = None,
) -> dict[str, Any]:
    clauses = ["created_at >= :since"]
    params: dict[str, Any] = {"since": since}
    if until is not None:
        clauses.append("created_at < :until")
        params["until"] = until
    if organization_id is not None:
        clauses.append("organization_id = :org")
        params["org"] = organization_id
    rows = (
        await db.execute(
            text(
                "SELECT model, count(*), coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0) "
                f"FROM llm_calls WHERE {' AND '.join(clauses)} GROUP BY model"
            ),
            params,
        )
    ).all()
    cost, unpriced, calls, tokens_in, tokens_out = 0.0, 0, 0, 0, 0
    models = []
    for model, n, tin, tout in rows:
        c = prices.cost_usd(model, int(tin), int(tout))
        calls += int(n)
        tokens_in += int(tin)
        tokens_out += int(tout)
        if c is None:
            unpriced += int(n)
        else:
            cost += c
        models.append({"model": model, "calls": int(n), "input_tokens": int(tin), "output_tokens": int(tout),
                       "cost_usd": round(c, 4) if c is not None else None})
    return {
        "cost_usd": round(cost, 4),
        "calls": calls,
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "unpriced_calls": unpriced,
        "models": models,
    }

