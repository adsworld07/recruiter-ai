"""D78: how well the Twin's calls match what recruiters did. Staff only.

Computed on request from tables the product already writes (decisions,
candidate_applications, hiring_goals and their roles row for the function,
interview_feedback, timeline_events, candidate_processing_jobs). No new table: nothing here is stored, and nothing
here changes a lane or contacts anyone.

What leaves this module is counts and account metadata only (D5, D30). No
candidate, application or decision ID, name, contact detail, resume text or
quote is ever in a response. Every count of 1 to 4 is replaced by "fewer than
5" before it leaves the server (D78 (a)), and so is a rate whose numerator or
remainder is under 5, so a small cell cannot be read back from its rate.
Known limit, stated in D78: a count hidden in one row can sometimes be worked
out by subtracting the rows that are shown from a total.

Words. This is "agreement with recruiters", never "accuracy": a recruiter's
choice is a signal about the Twin, not ground truth about the candidate.

Definitions (one place; the page repeats them):

- Twin's first call: the earliest decision with created_by = "twin" and no
  supersedes_decision_id, i.e. its read of the resume.
- Recruiter's call: the latest decision with created_by = "recruiter:<id>"
  that was not undone, among the actions that are a judgment of the person
  (advance, hold, reject, and the offer/hire steps, which imply advancing).
  "Withdrew" and "offer declined" are the candidate's choice, not a judgment,
  so they never count as the recruiter's call.
- Agreement: of the people the Twin made a call on (lane 1, strong match; or
  lane 3, not a match) and the recruiter then decided, the share where they
  went the same way. Lanes 2, 4 and 5 are the Twin leaving it to the
  recruiter; those are reported as "Needs you" resolutions, not as agreement.
- Period: applications added in the last 7 / 30 / 90 days, or all time. What
  happened to them since is counted whenever it happened.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.intelligence import function_taxonomy as ft

MIN_CELL = 5
PERIODS: dict[str, int | None] = {"7d": 7, "30d": 30, "90d": 90, "all": None}
UNKNOWN_FUNCTION = "Function not known"
# Workspaces Recruiter AI runs for itself (demos, practice, staff testing) are not pilots.
EXCLUDED_ACCOUNT_STATUSES = ("internal",)
LANES = ("1", "2", "3", "4", "5")
LANE_NAMES = {"1": "Strong match", "2": "Possible match", "3": "Not a match", "4": "Your call", "5": "Still open"}
OPEN_LANES = ("2", "4", "5")  # the Twin left the call to the recruiter

# A recruiter action (decisions.next_action = "recruiter_<action>") as a call on the person.
RECRUITER_CALL = {
    "advance": "advanced",
    "offer_made": "advanced",
    "offer_accepted": "advanced",
    "hired": "advanced",
    "hold": "held",
    "reject": "rejected",
}
# The candidate ended it. A fact about them, not the recruiter's judgment.
CANDIDATE_CHOICE = ("withdrew", "offer_declined")


# ── The one mapping from benchmark roles to the function taxonomy ─────────
# Part C compares a benchmark role family with the pilot roles of the same
# functions. The rubrics (evals/benchmark/rubrics/*.yaml) carry the same
# function_label; tests/test_platform_quality.py pins the two together.
BENCHMARK_ROLES: dict[str, tuple[str, str]] = {
    # code: (family, function in the j2 taxonomy)
    "BE": ("engineering", ft.SOFTWARE),
    "FE": ("engineering", ft.SOFTWARE),
    "FS": ("engineering", ft.SOFTWARE),
    "AI": ("engineering", ft.DATA_SCIENCE),
    "DE": ("engineering", ft.DATA_ENG),
    "PM": ("product_design", ft.PRODUCT),
    "PD": ("product_design", ft.PRODUCT_DESIGN),
    "UX": ("product_design", ft.PRODUCT_DESIGN),
    "PF": ("marketing_growth", ft.MARKETING),
    "GM": ("marketing_growth", ft.MARKETING),
    "CS": ("marketing_growth", ft.MARKETING),
    "BD": ("sales_business", ft.SALES),
    "AE": ("sales_business", ft.SALES),
    "OM": ("sales_business", ft.OPERATIONS),
    # A generalist has no single function; the benchmark maps it to the nearest (audit G2).
    "SG": ("startup", ft.OPERATIONS),
}
FAMILY_NAMES = {
    "engineering": "Engineering",
    "product_design": "Product and design",
    "marketing_growth": "Marketing and growth",
    "sales_business": "Sales and business",
    "startup": "Startup generalist",
}


def family_functions() -> dict[str, list[str]]:
    """Each benchmark family and the taxonomy functions its roles map to, in taxonomy order."""
    out: dict[str, set[str]] = defaultdict(set)
    for family, function in BENCHMARK_ROLES.values():
        out[family].add(function)
    return {fam: [f for f in ft.FUNCTIONS if f in fns] for fam, fns in out.items()}


def functions_not_benchmarked() -> list[str]:
    covered = {f for _fam, f in BENCHMARK_ROLES.values()}
    return [f for f in ft.FUNCTIONS if f not in covered]


# ── Small-cell rule (D78) ──────────────────────────────────────────────────


def wilson(successes: int, total: int) -> list[float] | None:
    if total == 0:
        return None
    z = 1.96
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def count_cell(n: int) -> dict[str, Any]:
    """A count as it may leave the server: the number, or "fewer than 5"."""
    return {"n": n} if n >= MIN_CELL else {"fewer_than": MIN_CELL}


def share_cell(k: int, n: int) -> dict[str, Any]:
    """k of n with a Wilson 95% bracket, unless that would show a cell under 5.

    no_cases          n == 0: nothing to measure (never shown as 0%)
    fewer_than_5_cases n < 5
    fewer_than_5_count k < 5 (the denominator may be shown)
    fewer_than_5_rest  n - k < 5 ("all but fewer than 5 of n")
    """
    if n == 0:
        return {"shown": False, "reason": "no_cases"}
    if n < MIN_CELL:
        return {"shown": False, "reason": "fewer_than_5_cases"}
    if k < MIN_CELL:
        return {"shown": False, "reason": "fewer_than_5_count", "of": n}
    if n - k < MIN_CELL:
        return {"shown": False, "reason": "fewer_than_5_rest", "of": n}
    return {"shown": True, "count": k, "of": n, "rate": round(k / n, 3), "wilson95": wilson(k, n)}


def median_cell(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"shown": False, "reason": "no_cases"}
    if len(values) < MIN_CELL:
        return {"shown": False, "reason": "fewer_than_5_cases"}
    return {"shown": True, "seconds": round(statistics.median(values)), "of": len(values)}


# ── Inputs (plain rows; the loader below reads them from the database) ─────


@dataclass(frozen=True)
class AppRow:
    id: UUID
    organization_id: UUID
    function: str  # a taxonomy member, or UNKNOWN_FUNCTION
    created_at: datetime


@dataclass(frozen=True)
class DecisionRow:
    id: UUID
    application_id: UUID
    lane: str
    created_by: str
    next_action: str
    created_at: datetime
    supersedes_decision_id: UUID | None = None


@dataclass
class Facts:
    """What happened to one application. Never leaves this module."""

    organization_id: UUID
    function: str
    twin_first_lane: str | None = None
    seconds_to_first_read: float | None = None
    recruiter_call: str | None = None  # advanced | held | rejected
    hired: bool = False
    recruiter_decisions: int = 0
    recruiter_undone: int = 0
    rejudgments: int = 0
    rejudgments_changed_lane: int = 0
    failed_read: bool = False
    interview_feedback: int = 0


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _action(d: DecisionRow) -> str | None:
    return d.next_action.removeprefix("recruiter_") if d.next_action.startswith("recruiter_") else None


def derive(
    apps: Iterable[AppRow],
    decisions: Iterable[DecisionRow],
    *,
    undone_ids: set[UUID],
    failed_app_ids: set[UUID] = frozenset(),  # type: ignore[assignment]
    feedback_by_app: dict[UUID, int] | None = None,
) -> list[Facts]:
    by_app: dict[UUID, list[DecisionRow]] = defaultdict(list)
    lane_of: dict[UUID, str] = {}
    for d in decisions:
        by_app[d.application_id].append(d)
        lane_of[d.id] = d.lane
    feedback_by_app = feedback_by_app or {}
    out = []
    for app in apps:
        f = Facts(organization_id=app.organization_id, function=app.function)
        rows = sorted(by_app.get(app.id, []), key=lambda d: _aware(d.created_at))
        twin = [d for d in rows if d.created_by == "twin"]
        first = next((d for d in twin if d.supersedes_decision_id is None), None)
        if first is not None:
            f.twin_first_lane = first.lane
            f.seconds_to_first_read = max(0.0, (_aware(first.created_at) - _aware(app.created_at)).total_seconds())
        for d in twin:
            if d.supersedes_decision_id is not None:
                f.rejudgments += 1
                f.rejudgments_changed_lane += lane_of.get(d.supersedes_decision_id) != d.lane
        recruiter = [d for d in rows if d.created_by.startswith("recruiter:")]
        f.recruiter_decisions = len(recruiter)
        f.recruiter_undone = sum(1 for d in recruiter if d.id in undone_ids)
        standing = [d for d in recruiter if d.id not in undone_ids]
        calls = [d for d in standing if _action(d) in RECRUITER_CALL]
        if calls:
            f.recruiter_call = RECRUITER_CALL[_action(calls[-1]) or ""]
        f.hired = any(_action(d) == "hired" for d in standing)
        f.failed_read = app.id in failed_app_ids
        f.interview_feedback = feedback_by_app.get(app.id, 0)
        out.append(f)
    return out


# ── Aggregation ────────────────────────────────────────────────────────────


@dataclass
class Tally:
    added: int = 0
    read: int = 0
    lanes: dict[str, int] = field(default_factory=lambda: {lane: 0 for lane in LANES})
    acted: int = 0
    called_and_acted: int = 0
    agreed: int = 0
    lane1_acted: int = 0
    lane1_rejected: int = 0
    not_lane1_acted: int = 0
    not_lane1_advanced: int = 0
    lane3_acted: int = 0
    lane3_advanced: int = 0
    open_outcomes: dict[str, dict[str, int]] = field(
        default_factory=lambda: {lane: {"advanced": 0, "held": 0, "rejected": 0, "undecided": 0} for lane in OPEN_LANES}
    )
    hires: dict[str, int] = field(default_factory=lambda: {lane: 0 for lane in (*LANES, "not_read")})
    recruiter_decisions: int = 0
    recruiter_undone: int = 0
    rejudgments: int = 0
    rejudgments_changed_lane: int = 0
    failed_reads: int = 0
    interview_feedback: int = 0
    first_read_seconds: list[float] = field(default_factory=list)

    def add(self, f: Facts) -> None:
        self.added += 1
        lane = f.twin_first_lane
        if lane is not None:
            self.read += 1
            if lane in self.lanes:
                self.lanes[lane] += 1
            if f.seconds_to_first_read is not None:
                self.first_read_seconds.append(f.seconds_to_first_read)
        call = f.recruiter_call
        if call is not None:
            self.acted += 1
            if lane in ("1", "3"):
                self.called_and_acted += 1
                self.agreed += (lane, call) in (("1", "advanced"), ("3", "rejected"))
            if lane == "1":
                self.lane1_acted += 1
                self.lane1_rejected += call == "rejected"
            elif lane is not None:
                self.not_lane1_acted += 1
                self.not_lane1_advanced += call == "advanced"
            if lane == "3":
                self.lane3_acted += 1
                self.lane3_advanced += call == "advanced"
        if lane in OPEN_LANES:
            self.open_outcomes[lane][call or "undecided"] += 1
        if f.hired:
            self.hires[lane if lane in LANES else "not_read"] += 1
        self.recruiter_decisions += f.recruiter_decisions
        self.recruiter_undone += f.recruiter_undone
        self.rejudgments += f.rejudgments
        self.rejudgments_changed_lane += f.rejudgments_changed_lane
        self.failed_reads += f.failed_read
        self.interview_feedback += f.interview_feedback

    def present(self) -> dict[str, Any]:
        """The tally as it may leave the server: every cell under 5 hidden."""
        return {
            "candidates_added": count_cell(self.added),
            "candidates_read": count_cell(self.read),
            "lane_mix": {lane: count_cell(n) for lane, n in self.lanes.items()},
            "recruiter_acted": count_cell(self.acted),
            "agreement": share_cell(self.agreed, self.called_and_acted),
            "twin_advanced_recruiter_rejected": share_cell(self.lane1_rejected, self.lane1_acted),
            "twin_not_advanced_recruiter_advanced": share_cell(self.not_lane1_advanced, self.not_lane1_acted),
            "not_a_match_recruiter_advanced": share_cell(self.lane3_advanced, self.lane3_acted),
            "needs_you_resolutions": {
                lane: {k: count_cell(v) for k, v in outcomes.items()} for lane, outcomes in self.open_outcomes.items()
            },
            "hires_by_first_lane": {lane: count_cell(n) for lane, n in self.hires.items()},
            "recruiter_undo_rate": share_cell(self.recruiter_undone, self.recruiter_decisions),
            "interview_rejudgments": count_cell(self.rejudgments),
            "interview_rejudgments_changed_lane": share_cell(self.rejudgments_changed_lane, self.rejudgments),
            "interview_feedback_submitted": count_cell(self.interview_feedback),
            "failed_reads": share_cell(self.failed_reads, self.added),
            "median_time_to_first_read": median_cell(self.first_read_seconds),
        }


def aggregate(facts: list[Facts], workspace_names: dict[UUID, str]) -> dict[str, Any]:
    overall = Tally()
    by_function: dict[str, Tally] = defaultdict(Tally)
    by_workspace: dict[UUID, Tally] = defaultdict(Tally)
    for f in facts:
        overall.add(f)
        by_function[f.function].add(f)
        by_workspace[f.organization_id].add(f)
    order = {name: i for i, name in enumerate((*ft.FUNCTIONS, UNKNOWN_FUNCTION))}
    return {
        "overall": overall.present(),
        "by_function": [
            {"function": name, **t.present()}
            for name, t in sorted(by_function.items(), key=lambda kv: order.get(kv[0], 99))
        ],
        "by_workspace": [
            {"organization_id": str(org), "name": workspace_names.get(org, "Unknown workspace"), **t.present()}
            for org, t in sorted(by_workspace.items(), key=lambda kv: (-kv[1].added, workspace_names.get(kv[0], "")))
        ],
        "_tallies": {"by_function": by_function},  # stripped before the response; used by side_by_side
    }


def side_by_side(by_function: dict[str, Tally], live: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Per benchmark family: its latest live benchmark agreement beside pilot agreement
    on roles of the same functions. `live` is {family: {"run_id", "git_commit", "created_at",
    "label_status", "outcome_agreement": {count, of, rate, wilson95}}}."""
    rows = []
    for family, functions in family_functions().items():
        pooled = Tally()
        for fn in functions:
            t = by_function.get(fn)
            if t is None:
                continue
            pooled.agreed += t.agreed
            pooled.called_and_acted += t.called_and_acted
        rows.append(
            {
                "family": family,
                "family_name": FAMILY_NAMES.get(family, family),
                "functions": functions,
                "roles": [code for code, (fam, _fn) in BENCHMARK_ROLES.items() if fam == family],
                "benchmark": live.get(family),
                "pilot_agreement": share_cell(pooled.agreed, pooled.called_and_acted),
            }
        )
    return rows


# ── Loading from the database ──────────────────────────────────────────────


def _function_of(label: str | None) -> str:
    return ft.canonical_function(label) or UNKNOWN_FUNCTION


async def load(db: AsyncSession, *, since: datetime | None) -> tuple[list[Facts], dict[UUID, str], dict[str, Any]]:
    """Read what the product already recorded. Returns (facts, workspace names, exclusions)."""
    excluded = {
        "account_statuses": list(EXCLUDED_ACCOUNT_STATUSES),
        "workspaces": int(
            (
                await db.execute(
                    text("SELECT count(*) FROM organizations WHERE account_status = ANY(:s)"),
                    {"s": list(EXCLUDED_ACCOUNT_STATUSES)},
                )
            ).scalar_one()
        ),
    }
    params: dict[str, Any] = {"s": list(EXCLUDED_ACCOUNT_STATUSES), "since": since}
    window = "AND a.created_at >= :since" if since is not None else ""
    app_rows = (
        await db.execute(
            text(
                f"""
                SELECT a.id, a.organization_id, a.created_at, r.function_label, o.name
                FROM candidate_applications a
                JOIN organizations o ON o.id = a.organization_id
                JOIN hiring_goals g ON g.id = a.hiring_goal_id
                LEFT JOIN roles r ON r.hiring_goal_id = g.id
                WHERE o.account_status <> ALL(:s) {window}
                """
            ),
            params,
        )
    ).all()
    apps = [AppRow(r.id, r.organization_id, _function_of(r.function_label), r.created_at) for r in app_rows]
    names = {r.organization_id: r.name for r in app_rows}
    scope = (
        "SELECT a.id FROM candidate_applications a JOIN organizations o ON o.id = a.organization_id "
        f"WHERE o.account_status <> ALL(:s) {window}"
    )
    decisions = [
        DecisionRow(r.id, r.application_id, r.lane, r.created_by, r.next_action, r.created_at, r.supersedes_decision_id)
        for r in (
            await db.execute(
                text(
                    "SELECT id, application_id, lane, created_by, next_action, created_at, supersedes_decision_id "
                    f"FROM decisions WHERE application_id IN ({scope})"
                ),
                params,
            )
        ).all()
    ]
    undone = {
        UUID(str(r[0]))
        for r in (
            await db.execute(
                text(
                    "SELECT event_data->>'undone_decision_id' FROM timeline_events "
                    f"WHERE event_data ? 'undone_decision_id' AND application_id IN ({scope})"
                ),
                params,
            )
        ).all()
        if r[0]
    }
    failed = {
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT DISTINCT application_id FROM candidate_processing_jobs "
                    f"WHERE status = 'failed' AND application_id IN ({scope})"
                ),
                params,
            )
        ).all()
    }
    feedback = {
        r[0]: int(r[1])
        for r in (
            await db.execute(
                text(
                    "SELECT application_id, count(*) FROM interview_feedback "
                    f"WHERE status = 'submitted' AND application_id IN ({scope}) GROUP BY 1"
                ),
                params,
            )
        ).all()
    }
    facts = derive(apps, decisions, undone_ids=undone, failed_app_ids=failed, feedback_by_app=feedback)
    return facts, names, excluded


def period_start(period: str, now: datetime | None = None) -> datetime | None:
    days = PERIODS[period]
    return None if days is None else (now or datetime.now(UTC)) - timedelta(days=days)


async def pilot_quality(db: AsyncSession, *, period: str, live: dict[str, dict[str, Any]]) -> dict[str, Any]:
    now = datetime.now(UTC)
    facts, names, excluded = await load(db, since=period_start(period, now))
    agg = aggregate(facts, names)
    tallies = agg.pop("_tallies")
    return {
        "as_of": now.isoformat(),
        "period": period,
        "min_cell": MIN_CELL,
        "excluded": excluded,
        "lane_names": LANE_NAMES,
        "taxonomy_version": ft.TAXONOMY_VERSION,
        "functions_not_benchmarked": functions_not_benchmarked(),
        **agg,
        "side_by_side": side_by_side(tallies["by_function"], live),
    }
