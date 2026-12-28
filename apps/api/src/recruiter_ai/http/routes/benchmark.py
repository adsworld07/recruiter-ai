"""Hire Benchmark Lab: the staff view (`/v1/platform/benchmark/...`), D65.

Recruiter AI staff only, through the same D30 gate as the rest of /v1/platform:
anyone else gets 404, signed-out callers 401. Operators read; only an owner
can start a run.

Where reports come from (D73): a run's JSON report, uploaded by an owner
and kept in `benchmark_reports`, which is how the deployed site shows them;
and, on a checkout, the runner's own files (evals/reports/benchmark) and the
committed dataset. It never reads customer or tenant tables. Candidates
appear by ID only (BE-X001): identity is stripped before a report is stored,
and names and contact details are never returned.

Starting a run (D65, amended by the operator 2026-12-21): only an owner, and
only when the server was started with RECRUITER_AI_EVAL_DATABASE_URL naming a
database whose name contains "eval", the same guard the runner applies. A
fake run is free. A live run uses the server's own GEMINI_API_KEY (it never
travels through the browser and never reaches a response, a log or a
stored report), needs the owner to confirm an estimate first, counts
against BENCHMARK_LIVE_RUNS_PER_DAY, is audit-logged when it starts and when
it ends, and its reports are stored in benchmark_reports when it finishes.
One run at a time across the server. Nothing here changes hiring behaviour.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from recruiter_ai.domain.models.benchmark import BenchmarkReport
from recruiter_ai.domain.models.platform import PlatformAuditEvent
from recruiter_ai.http.deps import DbDep, PlatformOwnerDep, PlatformStaffDep, SettingsDep
from recruiter_ai.platform import access
from recruiter_ai.platform import benchmark_launch as launches
from recruiter_ai.platform.benchmark import ReportRefused, clean_report, compare_reports, public_record, trend
from recruiter_ai.platform.pricing import load_price_table

router = APIRouter(prefix="/v1/platform/benchmark", tags=["platform"])


def _find_repo_root(start: Path) -> Path:
    """The checkout that holds evals/benchmark. A deployed image ships only the
    API's src, so there may be none: then the benchmark reports itself absent
    rather than failing at import (which would take every route down with it)."""
    for parent in start.parents:
        if (parent / "evals" / "benchmark").is_dir():
            return parent
    return start.parent


REPO_ROOT = _find_repo_root(Path(__file__).resolve())
STALE_AFTER_SECONDS = 15 * 60
ROLE_CODES = ("BE", "FE", "FS", "AI", "DE", "PM", "PD", "UX", "PF", "GM", "CS", "BD", "AE", "OM", "SG")
ROLE_KEYS = {
    "BE": "backend_engineer", "FE": "frontend_engineer", "FS": "fullstack_engineer", "AI": "ai_engineer",
    "DE": "data_engineer", "PM": "product_manager", "PD": "product_designer", "UX": "ux_ui_designer",
    "PF": "performance_marketing_manager", "GM": "growth_manager", "CS": "content_strategist",
    "BD": "business_development_manager", "AE": "sales_account_executive", "OM": "operations_manager",
    "SG": "startup_generalist",
}  # fmt: skip
LABELS_NOTE = "draft (author: Claude). Not Reviewer A or B; not ground truth until humans review them (D63)."
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
_children: dict[int, subprocess.Popen] = {}
_watchers: set[asyncio.Task] = set()
_finalize_lock = asyncio.Lock()
WATCH_SECONDS = 2.0
KILL_AFTER_SECONDS = 15.0
LIVE_STARTED, LIVE_FINISHED = "benchmark.live_run_started", "benchmark.live_run_finished"
logger = logging.getLogger("recruiter_ai.benchmark")


def _dataset_dir() -> Path:
    return REPO_ROOT / "evals" / "benchmark" / "dataset" / "example"


def _report_dir() -> Path:
    return Path(os.environ.get("RECRUITER_AI_BENCHMARK_REPORT_DIR") or REPO_ROOT / "evals" / "reports" / "benchmark")


def _dataset_here() -> bool:
    return (_dataset_dir() / "manifest.yaml").exists()


def _evals_on_path() -> None:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))


def _safe_run_id(run_id: str) -> str:
    if not run_id.startswith("bl-") or not all(c.isalnum() or c in "-_" for c in run_id) or len(run_id) > 80:
        raise HTTPException(status_code=404, detail="Run not found")
    return run_id


async def _read_report(db, run_id: str) -> tuple[dict[str, Any], str]:
    """A stored (uploaded) report first, then this checkout's report files."""
    run_id = _safe_run_id(run_id)
    row = (await db.execute(select(BenchmarkReport).where(BenchmarkReport.run_id == run_id))).scalar_one_or_none()
    if row is not None:
        return row.report, "uploaded"
    path = _report_dir() / f"{run_id}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Run not found")
    return json.loads(path.read_text()), "file"


def _row_from_report(rep: dict[str, Any], source: str) -> dict[str, Any]:
    s = rep.get("summary", {})
    failed = s.get("failed_candidates", {}).get("count", 0)
    return {
        "run_id": rep["run_id"], "mode": rep["mode"], "model": rep["model"], "source": source,
        "status": "complete" if not failed else "complete_with_failures",
        "done": rep["dataset"]["candidates"], "total": rep["dataset"]["candidates"], "failed": failed,
        "roles": rep["dataset"].get("roles"), "created_at": rep.get("created_at"),
        "dataset_version": rep["dataset"].get("version"), "git_commit": rep["provenance"].get("git_commit"),
        "prompt_version": rep["provenance"].get("prompt_version"), "mechanics_only": rep.get("mechanics_only", True),
        "label_status": s.get("label_status"), "outcome_agreement": s.get("metrics", {}).get("outcome_agreement"),
    }  # fmt: skip


async def _run_rows(db) -> list[dict[str, Any]]:
    """Every run: uploaded reports, this checkout's finished reports, and runs in progress or abandoned."""
    rows: dict[str, dict[str, Any]] = {}
    for row in (await db.execute(select(BenchmarkReport))).scalars():
        rows[row.run_id] = _row_from_report(row.report, _stored_source(row.report))
    stored = set(rows)
    d = _report_dir()
    if not d.exists():
        return _sorted(rows)
    now = time.time()
    for p in d.glob("bl-*.progress.json"):
        try:
            prog = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        status = prog.get("status", "running")
        if status == "running" and now - p.stat().st_mtime > STALE_AFTER_SECONDS:
            status = "incomplete"  # nothing written for 15 minutes: the process is gone
        if prog["run_id"] in rows:
            continue
        rows[prog["run_id"]] = {
            "run_id": prog["run_id"], "mode": prog.get("mode"), "status": status, "done": prog.get("done", 0),
            "total": prog.get("total"), "failed": prog.get("failed", 0), "model": prog.get("model"),
            "roles": prog.get("roles"), "started_at": prog.get("started_at"), "last": prog.get("last"),
            "updated_at": datetime.fromtimestamp(p.stat().st_mtime, UTC).isoformat(),
            "launch_id": prog.get("launch_id"),
        }  # fmt: skip
    for p in d.glob("bl-*.json"):
        if p.name.endswith((".progress.json", ".upload.json")):
            continue
        try:
            rep = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if rep["run_id"] in stored:
            continue
        rows[rep["run_id"]] = {
            **_row_from_report(rep, "file"),
            "started_at": rows.get(rep["run_id"], {}).get("started_at"),
        }
    return _sorted(rows)


def _stored_source(report: dict[str, Any]) -> str:
    return "live_run" if report.get("stored_from") == "live_run" else "uploaded"


def _sorted(rows: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows.values(), key=lambda r: r.get("created_at") or r.get("started_at") or "", reverse=True)


def _dataset_from_manifest() -> dict[str, Any]:
    import yaml

    manifest = yaml.safe_load((_dataset_dir() / "manifest.yaml").read_text())
    roles: dict[str, dict[str, Any]] = {}
    for row in manifest["candidates"]:
        r = roles.setdefault(row["role_code"], {"role_code": row["role_code"], "role_key": row["role_key"],
                                                "family": row["family"], "candidates": 0, "variants": 0})  # fmt: skip
        r["variants" if row["fairness_variant"] else "candidates"] += 1
    return {
        "version": manifest["dataset_version"], "seed": manifest["seed"],
        "generator_sha256": manifest["generator_sha256"], "synthetic": True,
        "candidates": sum(r["candidates"] for r in roles.values()),
        "variants": sum(r["variants"] for r in roles.values()),
        "scenarios": manifest["scenarios"], "roles": [roles[c] for c in ROLE_CODES if c in roles],
        "labels": LABELS_NOTE,
    }  # fmt: skip


def _dataset_from_report(rep: dict[str, Any]) -> dict[str, Any]:
    """On a server without the dataset (the deployed site): what the newest uploaded report says about it."""
    by_role: dict[str, dict[str, Any]] = {}
    scenarios: dict[str, set] = {}
    for r in rep["records"]:
        lab = r.get("label") or {}
        role = by_role.setdefault(
            r["role_code"],
            {"role_code": r["role_code"], "role_key": ROLE_KEYS.get(r["role_code"], r["role_code"]),
             "family": lab.get("family", ""), "candidates": 0, "variants": 0},
        )  # fmt: skip
        role["variants" if lab.get("pair_of") else "candidates"] += 1
        if lab.get("scenario") and not lab.get("pair_of"):
            scenarios.setdefault(lab["scenario"], set()).add(r["id"])
    roles = [by_role[c] for c in sorted(by_role, key=lambda c: ROLE_CODES.index(c) if c in ROLE_CODES else 99)]
    return {
        "version": rep["dataset"].get("version"),
        "seed": None,
        "generator_sha256": rep["dataset"].get("generator_sha256"),
        "synthetic": True,
        "candidates": sum(r["candidates"] for r in roles),
        "variants": sum(r["variants"] for r in roles),
        "scenarios": [{"name": n, "per_role": len(ids) // max(1, len(roles))} for n, ids in scenarios.items()],
        "roles": roles,
        "labels": LABELS_NOTE,
        "from_report": rep["run_id"],
    }


@router.get("")
async def benchmark_overview(request: Request, db: DbDep, _: PlatformStaffDep, settings: SettingsDep) -> dict[str, Any]:
    launch = await _catch_up(request.app.state.session_factory, settings) if _dataset_here() else None
    runs = await _run_rows(db)
    if _dataset_here():
        dataset = _dataset_from_manifest()
    else:
        newest = (
            await db.execute(select(BenchmarkReport).order_by(BenchmarkReport.uploaded_at.desc()).limit(1))
        ).scalar_one_or_none()
        dataset = _dataset_from_report(newest.report) if newest else None
    if dataset is None:
        return {"available": False, "runs": [], "dataset": None, "can_start": False,
                "start_refusal": _start_refusal(), "can_upload": True}  # fmt: skip
    live_refusal = await _live_refusal(db, settings) if _dataset_here() else _start_refusal()
    return {
        "available": True,
        "dataset": dataset,
        "can_start": _start_refusal() is None,
        "start_refusal": _start_refusal(),
        "live": {
            "can_start": live_refusal is None,
            "refusal": live_refusal,
            "runs_today": await _live_runs_today(db),
            "per_day": settings.benchmark_live_runs_per_day,
        },
        "launch": _launch_view(launch) if launch else None,
        "can_upload": True,
        "runs": runs,
    }


async def uploaded_run_summaries(db) -> list[dict[str, Any]]:
    """Every uploaded report's provenance and per-family summary, without its records (D79)."""
    rows = (
        await db.execute(
            text(
                "SELECT run_id, mode, model, mechanics_only, run_created_at, uploaded_at, "
                "report->'provenance'->>'git_commit' AS git_commit, report->'summary'->'by_family' AS by_family "
                "FROM benchmark_reports"
            )
        )
    ).all()
    return [
        {
            "run_id": r.run_id, "mode": r.mode, "model": r.model, "mechanics_only": r.mechanics_only,
            "created_at": (r.run_created_at or r.uploaded_at).isoformat(), "git_commit": r.git_commit,
            "by_family": r.by_family or {},
        }
        for r in rows
    ]  # fmt: skip


@router.get("/trend")
async def benchmark_trend(db: DbDep, _: PlatformStaffDep) -> dict[str, Any]:
    """How the benchmark moved across uploaded live runs, per role family (D79). Fake runs never appear."""
    return {**trend(await uploaded_run_summaries(db)), "labels_note": LABELS_NOTE}


@router.get("/runs/{run_id}")
async def benchmark_run(run_id: str, db: DbDep, _: PlatformStaffDep) -> dict[str, Any]:
    rep, source = await _read_report(db, run_id)
    records = [public_record(r) for r in rep["records"]]
    failed = [r for r in records if r["status"] != "ok"]
    return {
        "run_id": rep["run_id"], "mode": rep["mode"], "model": rep["model"], "caveat": rep["caveat"],
        "mechanics_only": rep.get("mechanics_only", True), "created_at": rep.get("created_at"),
        "dataset": rep["dataset"], "provenance": rep["provenance"], "llm_config": rep.get("llm_config"),
        "label_leak_check": rep.get("label_leak_check"), "identity_check": rep.get("identity_check"),
        "summary": rep["summary"], "failed_records": failed, "records": records, "source": source,
    }  # fmt: skip


@router.get("/runs/{run_id}/export")
async def benchmark_export(
    run_id: str, db: DbDep, _: PlatformStaffDep, format: Literal["json", "csv"] = Query(default="json")
) -> Response:
    rep, _source = await _read_report(db, run_id)
    records = [public_record(r) for r in rep["records"]]
    if format == "json":
        body = json.dumps({**{k: v for k, v in rep.items() if k != "records"}, "records": records}, indent=2)
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{rep["run_id"]}.json"'})  # fmt: skip
    import csv
    import io

    buf = io.StringIO()
    w = csv.writer(buf)
    keys = sorted({k for r in records for k in (r.get("requirement_states") or {})})
    w.writerow(["id", "role_code", "status", "lane", "eligibility", "function_state", *keys, "error"])
    for r in records:
        states = r.get("requirement_states") or {}
        w.writerow([r["id"], r["role_code"], r["status"], r.get("lane"), r.get("eligibility"),
                    r.get("function_state"), *[states.get(k, "") for k in keys], r.get("error") or ""])  # fmt: skip
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{rep["run_id"]}.csv"'})  # fmt: skip


@router.get("/compare")
async def benchmark_compare(
    db: DbDep, _: PlatformStaffDep, base: str = Query(...), candidate: str = Query(...)
) -> dict[str, Any]:
    (a, _sa), (b, _sb) = await _read_report(db, base), await _read_report(db, candidate)
    try:
        return compare_reports(a, b)
    except ReportRefused:
        if not _dataset_here():
            raise HTTPException(
                status_code=409,
                detail="One of these reports predates stored labels. Re-run it, or compare it on a checkout.",
            ) from None
    _evals_on_path()
    from evals.benchmark.compare import compare
    from evals.benchmark.labels import load_labels
    from evals.benchmark.rubric import load_rubrics

    return compare(a, b, load_labels(_dataset_dir()), load_rubrics())


@router.post("/reports", status_code=201)
async def upload_benchmark_report(request: Request, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    """Store a run's report so staff can read it on this server (D73). Owners only.

    The body is the runner's JSON report, as written to evals/reports/benchmark.
    Identity is stripped from every record before it is stored; a report that
    still carries a contact detail is refused.
    """
    raw = await request.body()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="That report is larger than 40 MB.")
    try:
        report = clean_report(json.loads(raw))
    except ValueError as exc:  # ReportRefused, or not JSON at all
        detail = str(exc) if isinstance(exc, ReportRefused) else "That file is not JSON."
        raise HTTPException(status_code=422, detail=detail) from None
    if not await _store(db, report, owner.user_id):
        raise HTTPException(status_code=409, detail=f"{report['run_id']} is already uploaded.")
    await access.record(
        db, actor_user_id=owner.user_id, action="benchmark.report_uploaded",
        details={"run_id": report["run_id"], "mode": report["mode"], "model": report["model"]},
    )  # fmt: skip
    await db.commit()
    return {"run_id": report["run_id"], "stored": True, "candidates": len(report["records"])}


async def _store(db, report: dict[str, Any], user_id: UUID) -> bool:
    """Add a cleaned report to benchmark_reports. False if that run is already stored."""
    exists = (await db.execute(select(BenchmarkReport.id).where(BenchmarkReport.run_id == report["run_id"]))).first()
    if exists:
        return False
    created = report.get("created_at")
    s = report["summary"]
    db.add(BenchmarkReport(
        run_id=report["run_id"], mode=report["mode"], model=str(report["model"])[:64],
        mechanics_only=bool(report.get("mechanics_only", True)),
        dataset_version=str(report["dataset"].get("version", ""))[:32], candidates=len(report["records"]),
        failed=int(s.get("failed_candidates", {}).get("count", 0)),
        run_created_at=datetime.fromisoformat(created) if isinstance(created, str) else None,
        uploaded_by_user_id=user_id, report=report,
    ))  # fmt: skip
    return True


def _eval_database_url() -> str | None:
    return os.environ.get("RECRUITER_AI_EVAL_DATABASE_URL")


def _start_refusal() -> str | None:
    url = _eval_database_url()
    if not _dataset_here():
        return "Runs start on a checkout of the code, then their reports are uploaded here."
    if not url:
        return (
            "This server has no eval database (RECRUITER_AI_EVAL_DATABASE_URL is not set), "
            "so runs start from the command line."
        )
    if "eval" not in url.rsplit("/", 1)[-1].split("?")[0]:
        return "The configured eval database's name does not contain 'eval', so no run will start."
    if any(p.poll() is None for p in _children.values()) or launches.lock_held(_report_dir()):
        return "A run is already in progress."
    return None


class StartRunIn(BaseModel):
    mode: Literal["resume", "resume_interview", "both"] = "both"
    roles: list[str] = Field(default_factory=list)
    fake: Literal["lexical", "empty"] = "lexical"
    pairs: bool = True
    # A live run uses the server's own key and costs money: it needs the owner's
    # confirmation of the estimate the page showed (D65, amended 2026-12-21).
    live: bool = False
    confirm: bool = False


def _today_utc() -> datetime:
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


async def _live_runs_today(db) -> int:
    q = (
        select(func.count())
        .select_from(PlatformAuditEvent)
        .where(PlatformAuditEvent.action == LIVE_STARTED, PlatformAuditEvent.created_at >= _today_utc())
    )
    return int((await db.execute(q)).scalar_one())


async def _live_refusal(db, settings) -> str | None:
    """Why a live run cannot start now, in words the page shows; None when it can."""
    refusal = _start_refusal()
    if refusal:
        return refusal
    if settings.gemini_api_key is None:
        return "This server has no GEMINI_API_KEY, so a live run cannot start here."
    cap = settings.benchmark_live_runs_per_day
    if cap == 0:
        return "Live runs are off on this server (BENCHMARK_LIVE_RUNS_PER_DAY is 0)."
    used = await _live_runs_today(db)
    if used >= cap:
        return (
            f"Today's limit of {cap} live run{'s' if cap != 1 else ''} is used ({used} started since 00:00 UTC). "
            "It resets at 00:00 UTC; BENCHMARK_LIVE_RUNS_PER_DAY sets the limit."
        )
    return None


def _dataset_roles() -> list[str]:
    """The roles this checkout's dataset actually holds, in display order."""
    import yaml

    manifest = yaml.safe_load((_dataset_dir() / "manifest.yaml").read_text())
    held = {r["role_code"] for r in manifest["candidates"]}
    return [c for c in ROLE_CODES if c in held]


def _candidates(roles: list[str], pairs: bool) -> int:
    import yaml

    manifest = yaml.safe_load((_dataset_dir() / "manifest.yaml").read_text())
    want = set(roles or ROLE_CODES)
    return sum(1 for r in manifest["candidates"] if r["role_code"] in want and (pairs or not r["fairness_variant"]))


def _models(settings) -> list[str]:
    return [settings.llm_understand_model, settings.llm_extract_model, settings.llm_judge_model,
            settings.llm_synthesize_model]  # fmt: skip


async def _live_reports(db) -> list[dict[str, Any]]:
    """Live reports, newest first: stored ones, then this checkout's files."""
    rows = (
        await db.execute(
            select(BenchmarkReport.report)
            .where(BenchmarkReport.model == "live", BenchmarkReport.mechanics_only.is_(False))
            .order_by(BenchmarkReport.run_created_at.desc().nulls_last())
            .limit(6)
        )
    ).scalars()
    reports = list(rows)
    d = _report_dir()
    if d.exists():
        for p in d.glob("bl-*.json"):
            if p.name.endswith((".progress.json", ".upload.json")):
                continue
            try:
                rep = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if launches.is_live(rep):
                reports.append(rep)
    return sorted(reports, key=lambda r: r.get("created_at") or "", reverse=True)


async def _estimate(db, settings, mode: str, roles: list[str], pairs: bool) -> dict[str, Any]:
    return launches.estimate(
        mode=mode, candidates=_candidates(roles, pairs), live_reports=await _live_reports(db),
        prices=load_price_table(settings.llm_prices_usd_per_mtok), models=_models(settings),
    )  # fmt: skip


def _check_roles(roles: list[str]) -> None:
    bad = [r for r in roles if r not in _dataset_roles()]
    if bad:
        raise HTTPException(status_code=422, detail=f"Unknown roles: {', '.join(bad)}")


@router.get("/estimate")
async def benchmark_estimate(
    db: DbDep,
    _: PlatformOwnerDep,
    settings: SettingsDep,
    mode: Literal["resume", "resume_interview", "both"] = Query(default="both"),
    roles: str = Query(default=""),
    pairs: bool = Query(default=True),
) -> dict[str, Any]:
    """What a live run would cost, shown to the owner before it starts."""
    if not _dataset_here():
        raise HTTPException(status_code=409, detail="The benchmark dataset is not on this server.")
    codes = [r for r in roles.split(",") if r]
    _check_roles(codes)
    return {
        **await _estimate(db, settings, mode, codes, pairs),
        "roles": codes or _dataset_roles(),
        "pairs": pairs,
        "runs_today": await _live_runs_today(db),
        "per_day": settings.benchmark_live_runs_per_day,
        "refusal": await _live_refusal(db, settings),
    }


@router.post("/runs", status_code=202)
async def start_benchmark_run(
    payload: StartRunIn, request: Request, db: DbDep, owner: PlatformOwnerDep, settings: SettingsDep
) -> dict[str, Any]:
    """Start a run. Fake runs are free; a live run needs `confirm` and fits under the daily cap (D65)."""
    if not _dataset_here():
        raise HTTPException(
            status_code=409, detail="The benchmark dataset is not on this server; runs start on a checkout."
        )
    _check_roles(payload.roles)
    if payload.live and not payload.confirm:
        raise HTTPException(status_code=422, detail="A live run starts only after you confirm its estimate.")
    refusal = await _live_refusal(db, settings) if payload.live else _start_refusal()
    if refusal:
        raise HTTPException(status_code=409, detail=refusal)
    estimate = await _estimate(db, settings, payload.mode, payload.roles, payload.pairs) if payload.live else None
    directory = _report_dir()
    lock = launches.RunLock(directory)
    if not lock.acquire():
        raise HTTPException(status_code=409, detail="A run is already in progress.")
    launch_id = uuid4().hex[:12]
    cmd = [sys.executable, "-m", "evals.benchmark.run", "--mode", payload.mode, "--out", str(directory),
           "--pairs" if payload.pairs else "--no-pairs", "--launch-id", launch_id]  # fmt: skip
    cmd += ["--live"] if payload.live else ["--fake", payload.fake]
    if payload.roles:
        cmd += ["--roles", ",".join(payload.roles)]
    env = launches.child_env(
        os.environ, settings=settings, eval_database_url=_eval_database_url() or "", live=payload.live,
        pythonpath=os.pathsep.join([str(REPO_ROOT / "apps" / "api" / "src"), str(REPO_ROOT)]),
    )  # fmt: skip
    try:
        with open(directory / f"launch-{launch_id}.log", "w") as log:
            # The child inherits the lock and holds it for as long as it runs (one run at a time).
            proc = subprocess.Popen(cmd, cwd=REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True, pass_fds=(lock.fd,))  # fmt: skip
    finally:
        lock.release()
        del env
    _children[proc.pid] = proc
    record = {
        "launch_id": launch_id, "live": payload.live, "mode": payload.mode,
        "roles": payload.roles or _dataset_roles(), "pairs": payload.pairs,
        "fake": None if payload.live else payload.fake,
        "candidates": _candidates(payload.roles, payload.pairs), "estimate": estimate, "pid": proc.pid,
        "started_at": datetime.now(UTC).isoformat(), "started_by": str(owner.user_id), "status": "running",
    }  # fmt: skip
    launches.write_launch(directory, record)
    if payload.live:
        await access.record(db, actor_user_id=owner.user_id, action=LIVE_STARTED, details=_audit_details(record))
        await db.commit()
    task = asyncio.create_task(_watch(request.app.state.session_factory, settings, launch_id, proc))
    _watchers.add(task)
    task.add_done_callback(_watchers.discard)
    return {"started": True, "launch_id": launch_id, "pid": proc.pid, "mode": payload.mode,
            "fake": record["fake"], "roles": record["roles"], "live": payload.live, "estimate": estimate}  # fmt: skip


@router.post("/runs/stop")
async def stop_benchmark_run(request: Request, owner: PlatformOwnerDep, settings: SettingsDep) -> dict[str, Any]:
    """End the run in progress. It is recorded as stopped; what it finished stays."""
    if not _dataset_here():
        raise HTTPException(status_code=409, detail="No run is in progress.")
    directory = _report_dir()
    active = next((r for r in launches.all_launches(directory) if r.get("status") in ("running", "stopping")), None)
    if active is None or not _is_running(active):
        if active is not None:
            await _finalize(request.app.state.session_factory, settings, active["launch_id"])
        raise HTTPException(status_code=409, detail="No run is in progress.")
    active.update(status="stopping", stop_requested_at=datetime.now(UTC).isoformat(), stopped_by=str(owner.user_id))
    launches.write_launch(directory, active)
    _signal_run(active["pid"], signal.SIGTERM)
    return {"stopping": True, "launch_id": active["launch_id"]}


def _signal_run(pid: int, sig: int) -> None:
    """Signal the run's process group (it was started in a session of its own)."""
    try:
        if os.getpgid(pid) == pid:
            os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _is_running(record: dict[str, Any]) -> bool:
    proc = _children.get(record.get("pid") or 0)
    if proc is not None:
        return proc.poll() is None
    return launches.lock_held(_report_dir())  # started by another API process: its run holds the lock


async def _watch(session_factory, settings, launch_id: str, proc: subprocess.Popen) -> None:
    """Wait for the run to end, then record it (and store a live run's reports)."""
    try:
        while proc.poll() is None:
            rec = launches.read_launch(_report_dir(), launch_id) or {}
            asked = rec.get("stop_requested_at")
            if asked and (datetime.now(UTC) - datetime.fromisoformat(asked)).total_seconds() > KILL_AFTER_SECONDS:
                _signal_run(proc.pid, signal.SIGKILL)
            await asyncio.sleep(WATCH_SECONDS)
        _children.pop(proc.pid, None)
        await _finalize(session_factory, settings, launch_id, exit_code=proc.returncode)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # the next overview catches up; never let the key near a log line
        logger.warning("benchmark.watch_failed launch_id=%s error=%s", launch_id, type(exc).__name__)


async def _catch_up(session_factory, settings) -> dict[str, Any] | None:
    """Record any run that ended while nobody was watching (an API restart). Returns the newest launch."""
    directory = _report_dir()
    if not directory.exists():
        return None
    records = launches.all_launches(directory)
    for rec in records:
        if rec.get("status") in ("running", "stopping") and not _is_running(rec):
            proc = _children.get(rec.get("pid") or 0)
            await _finalize(session_factory, settings, rec["launch_id"], exit_code=proc.returncode if proc else None)
    return launches.read_launch(directory, records[0]["launch_id"]) if records else None


def _audit_details(rec: dict[str, Any]) -> dict[str, Any]:
    est = rec.get("estimate") or {}
    return {"launch_id": rec["launch_id"], "roles": rec["roles"], "mode": rec["mode"], "pairs": rec["pairs"],
            "candidates": rec["candidates"], "estimated_cost_usd": est.get("cost_usd"),
            "estimated_input_tokens": est.get("input_tokens"), "estimated_output_tokens": est.get("output_tokens"),
            "estimate_basis": est.get("basis")}  # fmt: skip


async def _finalize(session_factory, settings, launch_id: str, exit_code: int | None = None) -> None:
    """Close a launch that has ended: its result, its progress files, and for a live run the
    stored reports and the audit event. Idempotent; the key is scrubbed from everything it wrote."""
    directory = _report_dir()
    async with _finalize_lock:
        rec = launches.read_launch(directory, launch_id)
        if rec is None or rec.get("status") not in ("running", "stopping") or _is_running(rec):
            return
        key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else None
        progress, report_paths = launches.files_of(directory, launch_id)
        run_ids, stored, refused, failed, tin, tout = [], [], {}, 0, 0, 0
        async with session_factory() as db:
            for path in report_paths:
                launches.redact_file(path, key)
                rep = json.loads(path.read_text())
                run_ids.append(rep["run_id"])
                failed += int(rep.get("summary", {}).get("failed_candidates", {}).get("count", 0))
                i, o = launches.usage_of(rep)
                tin, tout = tin + i, tout + o
                if not rec["live"]:
                    continue
                try:
                    cleaned = clean_report(json.loads(launches.redact(json.dumps(rep), key)))
                except ReportRefused as exc:
                    refused[rep["run_id"]] = str(exc)
                    continue
                cleaned["stored_from"] = "live_run"
                if await _store(db, cleaned, UUID(rec["started_by"])):
                    stored.append(rep["run_id"])
            launches.redact_file(directory / f"launch-{launch_id}.log", key)
            stopped = bool(rec.get("stop_requested_at"))
            if stopped:
                result = "stopped"
            elif len(report_paths) < len(launches.modes_for(rec["mode"])):
                result = "failed"  # the process ended before writing every report
            else:
                result = "complete_with_failures" if failed else "complete"
            for prog in progress:
                if prog.get("status") == "running":
                    path = Path(prog.pop("_path"))
                    prog.update(status="stopped" if stopped else "incomplete", updated_at=datetime.now(UTC).isoformat())
                    path.write_text(json.dumps(prog, indent=2))
            cost = launches.cost_from_usage(tin, tout, load_price_table(settings.llm_prices_usd_per_mtok),
                                            _models(settings)) if rec["live"] else None  # fmt: skip
            rec.update(status=result, finished_at=datetime.now(UTC).isoformat(), run_ids=run_ids,
                       stored_run_ids=stored, store_refused=refused, failed=failed, input_tokens=tin,
                       output_tokens=tout, cost_usd=cost, exit_code=exit_code)  # fmt: skip
            if rec["live"]:
                await access.record(
                    db, actor_user_id=UUID(rec["started_by"]), action=LIVE_FINISHED,
                    details={**_audit_details(rec), "result": result, "run_ids": run_ids, "stored_run_ids": stored,
                             "store_refused": refused, "failed_candidates": failed, "input_tokens": tin,
                             "output_tokens": tout, "cost_usd_from_tokens": cost, "exit_code": exit_code,
                             "stopped_by": rec.get("stopped_by")},
                )  # fmt: skip
            await db.commit()
        launches.write_launch(directory, rec)


def _launch_view(rec: dict[str, Any]) -> dict[str, Any]:
    """What the page shows about the newest run started from it: never the command, env or log."""
    progress, _reports = launches.files_of(_report_dir(), rec["launch_id"])
    modes = launches.modes_for(rec["mode"])
    parts = [
        {"run_id": p["run_id"], "mode": p.get("mode"), "status": p.get("status"), "done": p.get("done", 0),
         "total": p.get("total"), "failed": p.get("failed", 0), "last": p.get("last")}
        for p in progress
    ]  # fmt: skip
    keep = ("launch_id", "live", "mode", "roles", "pairs", "fake", "candidates", "estimate", "started_at", "status",
            "stop_requested_at", "finished_at", "run_ids", "stored_run_ids", "store_refused", "failed",
            "input_tokens", "output_tokens", "cost_usd")  # fmt: skip
    return {
        **{k: rec.get(k) for k in keep},
        "parts": parts,
        "done": sum(p["done"] for p in parts),
        "total": rec["candidates"] * len(modes),
        "failed_so_far": sum(p["failed"] for p in parts),
    }
