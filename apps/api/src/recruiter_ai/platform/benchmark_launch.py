"""Runs started from /admin/benchmark (D65, amended by the operator 2026-12-21).

An owner may start a run from the page, fake or live. This module holds the
parts that are not HTTP:

- the estimate shown before a live run starts (from the token usage of the
  last live report, else the guide's per-candidate figures);
- the child process's environment: only what evals/benchmark/run.py needs,
  and the server's own GEMINI_API_KEY only for a live run;
- redaction, so the key can never reach a stored report or a log file;
- the server-wide lock (one run at a time), an flock the run's own process
  holds for exactly as long as it lives, across API workers and restarts;
- the launch record, a small JSON file beside the run's progress files.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from recruiter_ai.platform.pricing import PriceTable

LIVE_MODES = ("resume", "resume_interview")
# The guide's estimate (docs/BENCHMARK_LAB.md), used until a live
# report exists: characters this benchmark sent the model in the test run at 4
# characters a token, and output at about 40% of input (Twin Lab live runs).
GUIDE_TOKENS_PER_CANDIDATE: dict[str, tuple[int, int]] = {
    "resume": (3_000, 1_200),
    "resume_interview": (3_800, 1_520),
}
RETRY_MARGIN = 0.2  # the guide: "plus 10 to 20% for retries"
LLM_SETTINGS = (
    "llm_default_provider",
    "llm_model_config_version",
    "llm_understand_model",
    "llm_extract_model",
    "llm_judge_model",
    "llm_synthesize_model",
    "llm_call_timeout_seconds",
)
SAFE_PARENT_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TZ", "SYSTEMROOT")
REDACTED = "[redacted]"
LOCK_NAME = ".benchmark-run.lock"


def modes_for(mode: str) -> tuple[str, ...]:
    return LIVE_MODES if mode == "both" else (mode,)


# ── The estimate ──────────────────────────────────────────────────────────


def tokens_per_candidate(report: dict[str, Any]) -> tuple[float, float, int] | None:
    """Mean input and output tokens per candidate in a live report, over candidates that finished."""
    rows = [
        r["llm_usage"]
        for r in report.get("records", [])
        if r.get("status") == "ok" and isinstance(r.get("llm_usage"), dict) and r["llm_usage"].get("calls")
    ]
    if not rows:
        return None
    n = len(rows)
    return (
        sum(int(u.get("input_tokens") or 0) for u in rows) / n,
        sum(int(u.get("output_tokens") or 0) for u in rows) / n,
        n,
    )


def is_live(report: dict[str, Any]) -> bool:
    return report.get("model") == "live" and report.get("mechanics_only") is False


def estimate(
    *,
    mode: str,
    candidates: int,
    live_reports: Iterable[dict[str, Any]],
    prices: PriceTable,
    models: Iterable[str],
) -> dict[str, Any]:
    """What a live run would cost. `live_reports` newest first; the newest live report of each mode is used."""
    per_mode: dict[str, dict[str, Any]] = {}
    newest: dict[str, dict[str, Any]] = {}
    for rep in live_reports:
        if is_live(rep) and rep.get("mode") in LIVE_MODES and rep["mode"] not in newest:
            if tokens_per_candidate(rep):
                newest[rep["mode"]] = rep
    for m in modes_for(mode):
        rep = newest.get(m)
        measured = tokens_per_candidate(rep) if rep else None
        if measured:
            tin, tout, n = measured
            per_mode[m] = {"input_tokens": round(tin), "output_tokens": round(tout), "basis": "last_live_report",
                           "run_id": rep["run_id"], "measured_candidates": n}  # fmt: skip
        else:
            tin, tout = GUIDE_TOKENS_PER_CANDIDATE[m]
            per_mode[m] = {"input_tokens": tin, "output_tokens": tout, "basis": "guide"}
    input_tokens = sum(p["input_tokens"] for p in per_mode.values()) * candidates
    output_tokens = sum(p["output_tokens"] for p in per_mode.values()) * candidates
    # Every step may use a different model; price the run at the dearest one, so it is never under-stated.
    priced = [(m, prices.price_for(m)) for m in sorted(set(models))]
    known = [(m, p) for m, p in priced if p is not None]
    unpriced = [m for m, p in priced if p is None]
    cost = None
    price_model = None
    if known and not unpriced:
        price_model, price = max(known, key=lambda mp: mp[1][0] + mp[1][1])
        cost = (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000
    bases = {p["basis"] for p in per_mode.values()}
    return {
        "mode": mode,
        "candidates": candidates,
        "candidate_runs": candidates * len(per_mode),
        "per_candidate": per_mode,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": round(cost, 4) if cost is not None else None,
        "cost_usd_with_retries": round(cost * (1 + RETRY_MARGIN), 4) if cost is not None else None,
        "priced_at": price_model,
        "unpriced_models": unpriced,
        "basis": "last_live_report" if bases == {"last_live_report"} else "guide" if bases == {"guide"} else "mixed",
    }


def cost_from_usage(input_tokens: int, output_tokens: int, prices: PriceTable, models: Iterable[str]) -> float | None:
    """Tokens a finished run used, at the same (dearest) price the estimate used."""
    priced = [prices.price_for(m) for m in set(models)]
    if not priced or any(p is None for p in priced):
        return None
    price = max(priced, key=lambda p: p[0] + p[1])  # type: ignore[index]
    return round((input_tokens * price[0] + output_tokens * price[1]) / 1_000_000, 4)  # type: ignore[index]


def usage_of(report: dict[str, Any]) -> tuple[int, int]:
    rows = [r.get("llm_usage") or {} for r in report.get("records", [])]
    return sum(int(u.get("input_tokens") or 0) for u in rows), sum(int(u.get("output_tokens") or 0) for u in rows)


# ── The child process ─────────────────────────────────────────────────────


def child_env(
    parent: Mapping[str, str],
    *,
    settings: Any,
    eval_database_url: str,
    pythonpath: str,
    live: bool,
) -> dict[str, str]:
    """Only what run.py needs. Built from nothing, so no other secret of the server's can reach the run."""
    env = {k: parent[k] for k in SAFE_PARENT_ENV if k in parent}
    for name in LLM_SETTINGS:  # the server's own model assignments, so the run measures what it would use
        value = getattr(settings, name, None)
        if value is not None:
            env[name.upper()] = str(value)
    env["RECRUITER_AI_EVAL_DATABASE_URL"] = eval_database_url
    env["PYTHONPATH"] = pythonpath
    env["PYTHONUNBUFFERED"] = "1"
    if live:
        key = settings.gemini_api_key
        if key is None:
            raise ValueError("no GEMINI_API_KEY")
        env["GEMINI_API_KEY"] = key.get_secret_value()
    return env


def redact(text: str, secret: str | None) -> str:
    if not secret or len(secret) < 8:
        return text
    return text.replace(secret, REDACTED)


def redact_file(path: Path, secret: str | None) -> bool:
    """Rewrite a file without the secret in it. True if it held the secret."""
    if not secret or not path.exists():
        return False
    text = path.read_text(errors="replace")
    if secret not in text:
        return False
    path.write_text(redact(text, secret))
    return True


# ── One run at a time ─────────────────────────────────────────────────────


class RunLock:
    """An exclusive flock on a file in the report directory.

    The API takes it, hands the descriptor to the run's process (pass_fds) and
    closes its own copy, so the lock is released exactly when the run's process
    ends, whichever API process started it and even if that process restarts.
    """

    def __init__(self, directory: Path):
        self.path = directory / LOCK_NAME
        self.fd: int | None = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            if exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                return False
            raise
        self.fd = fd
        return True

    def release(self) -> None:
        """Close this process's copy (the child keeps the lock if it inherited it)."""
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def lock_held(directory: Path) -> bool:
    lock = RunLock(directory)
    if not lock.acquire():
        return True
    fcntl.flock(lock.fd, fcntl.LOCK_UN)  # type: ignore[arg-type]
    lock.release()
    return False


# ── The launch record ─────────────────────────────────────────────────────


def launch_path(directory: Path, launch_id: str) -> Path:
    return directory / f"launch-{launch_id}.json"


def write_launch(directory: Path, record: dict[str, Any]) -> None:
    record["updated_at"] = datetime.now(UTC).isoformat()
    path = launch_path(directory, record["launch_id"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2))
    tmp.replace(path)


def read_launch(directory: Path, launch_id: str) -> dict[str, Any] | None:
    path = launch_path(directory, launch_id)
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def all_launches(directory: Path) -> list[dict[str, Any]]:
    out = []
    for p in directory.glob("launch-*.json"):
        try:
            out.append(json.loads(p.read_text()))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda r: r.get("started_at") or "", reverse=True)


def files_of(directory: Path, launch_id: str) -> tuple[list[dict[str, Any]], list[Path]]:
    """This launch's progress files (as read) and its finished report files."""
    progress, reports = [], []
    for p in directory.glob("bl-*.json"):
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if data.get("launch_id") != launch_id:
            continue
        if p.name.endswith(".progress.json"):
            progress.append({**data, "_path": str(p)})
        elif not p.name.endswith(".upload.json"):
            reports.append(p)
    return sorted(progress, key=lambda r: r.get("started_at") or ""), sorted(reports)
