"""D65, amended by the operator (2026-12-21): an owner starts a LIVE benchmark run from the page.

The safeguards, each pinned here:
- owner only; operators read and are refused; anyone else gets 404;
- the server's own GEMINI_API_KEY reaches the run's process and nothing else:
  not a response, not a log line, not the run's log file, not a stored report;
- the child receives only what run.py needs;
- an estimate first, and a live run starts only once the owner confirms it;
- one run at a time across the server (an flock the run's own process holds);
- a daily cap on live runs (BENCHMARK_LIVE_RUNS_PER_DAY);
- an eval database, as before;
- audit events when it starts and when it ends, with tokens and the estimate;
- the finished report stored in benchmark_reports with the upload's checks;
- Stop ends the run and records it as stopped; failed candidates stay failed.

The run's process is a stand-in script, started as a real process with the
real environment, lock and log file, that writes what run.py writes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain.models.benchmark import BenchmarkReport
from recruiter_ai.domain.models.platform import PlatformAuditEvent
from recruiter_ai.domain.models.user import User
from recruiter_ai.http.routes import benchmark
from recruiter_ai.platform import benchmark_launch as launches

PASSWORD = "password123"
KEY = "AIzaTEST-live-key-0123456789-never-shown"
EVAL_URL = "postgresql+asyncpg://u@h:5432/recruiter_ai_bench_eval"

CHILD = r'''
import json, os, sys, time
args = sys.argv[1:]
arg = lambda n: args[args.index(n) + 1] if n in args else None
out, launch, mode = arg("--out"), arg("--launch-id"), arg("--mode")
key = os.environ.get("GEMINI_API_KEY", "")
# Names only, so the test can see what the process was given without writing a value down.
json.dump(sorted(os.environ), open(os.path.join(out, f"env-names-{launch}.json"), "w"))
print(f"provider said: API key {key} not valid", flush=True)  # the worst case: a library echoes the key
modes = ["resume", "resume_interview"] if mode == "both" else [mode]
for i, m in enumerate(modes):
    run_id = f"bl-20261221T00000{i}Z-{m}-{launch[:6]}"
    prog = {"run_id": run_id, "mode": m, "status": "running", "total": 2, "done": 0, "failed": 0,
            "model": "live" if "--live" in args else "fake-lexical", "launch_id": launch}
    json.dump(prog, open(os.path.join(out, f"{run_id}.progress.json"), "w"))
    while os.path.exists(os.path.join(out, "hold")):
        time.sleep(0.05)
    lab = {"scenario": "ideal", "family": "engineering", "pair_of": None, "status": "draft", "expected": "advance"}
    usage = {"calls": 3, "failed_calls": 0, "input_tokens": 2000, "output_tokens": 800}
    records = [
        {"id": "BE-X001", "role_code": "BE", "mode": m, "status": "ok", "error": None, "lane": "1",
         "requirement_states": {}, "evidence": [], "label": lab, "llm_usage": usage},
        {"id": "BE-X002", "role_code": "BE", "mode": m, "status": "failed", "attempts": 2,
         "error": f"ClientError: 400 API key not valid: {key}", "llm_usage": {"calls": 1, "input_tokens": 100,
         "output_tokens": 0}},
    ]
    report = {"harness": "hire-benchmark-lab", "run_id": run_id, "mode": m,
              "model": "live" if "--live" in args else "fake-lexical", "mechanics_only": "--live" not in args,
              "caveat": "Live model on synthetic data.", "created_at": f"2026-12-21T00:00:0{i}+00:00",
              "dataset": {"version": "bench-v1", "generator_sha256": "x", "candidates": 2, "roles": ["BE"],
                          "includes_pairs": True},
              "provenance": {"git_commit": "abc", "prompt_version": "src-1"}, "launch_id": launch,
              "label_leak_check": {"leaked": False}, "identity_check": {"identity_in_judge_input": False},
              "summary": {"failed_candidates": {"count": 1, "ids": ["BE-X002"], "errors": {}},
                          "label_status": {"draft": 2}, "metrics": {}, "by_family": {}, "fairness_pairs": []},
              "records": records}
    json.dump(report, open(os.path.join(out, f"{run_id}.json"), "w"))
    prog.update(status="complete_with_failures", done=2, failed=1)
    json.dump(prog, open(os.path.join(out, f"{run_id}.progress.json"), "w"))
'''


@pytest.fixture
def lab(tmp_path, monkeypatch, app):
    """A report directory, an eval database, the server's key, and a stand-in run.py."""
    monkeypatch.setenv("RECRUITER_AI_BENCHMARK_REPORT_DIR", str(tmp_path))
    monkeypatch.setenv("RECRUITER_AI_EVAL_DATABASE_URL", EVAL_URL)
    monkeypatch.setenv("SECRET_KEY_FOR_SOMETHING_ELSE", "do-not-pass-me")
    monkeypatch.setattr(app.state.settings, "gemini_api_key", SecretStr(KEY))
    monkeypatch.setattr(app.state.settings, "benchmark_live_runs_per_day", 3)
    monkeypatch.setattr(benchmark, "_children", {})
    monkeypatch.setattr(benchmark, "WATCH_SECONDS", 0.05)
    script = tmp_path.parent / f"child-{tmp_path.name}.py"
    script.write_text(CHILD)
    real_popen = benchmark.subprocess.Popen
    commands: list[list[str]] = []

    def popen(cmd, **kw):
        assert cmd[1:3] == ["-m", "evals.benchmark.run"]
        commands.append(cmd)
        return real_popen([sys.executable, str(script), *cmd[3:]], **kw)

    monkeypatch.setattr(benchmark.subprocess, "Popen", popen)
    yield {"dir": tmp_path, "commands": commands}
    (tmp_path / "hold").unlink(missing_ok=True)
    for t in list(benchmark._watchers):
        t.cancel()


async def _staff(client, session_factory, email, role):
    await register_user(client, email=email, organization_name=f"{role} HQ", name=role)
    async with session_factory() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one()
        user.platform_role = role
        await db.commit()
    client.cookies.clear()
    assert (await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200


async def _clear(session_factory):
    async with session_factory() as db:
        for row in (await db.execute(select(BenchmarkReport))).scalars():
            await db.delete(row)
        for row in (await db.execute(select(PlatformAuditEvent))).scalars():
            await db.delete(row)
        await db.commit()


async def _until(client, predicate, seconds=15.0):
    for _ in range(int(seconds / 0.1)):
        body = (await client.get("/v1/platform/benchmark")).json()
        if predicate(body):
            return body
        await asyncio.sleep(0.1)
    raise AssertionError(f"timed out; last overview launch: {body.get('launch')}")


def _finished(body):
    return body.get("launch") and body["launch"]["status"] not in ("running", "stopping")


LIVE = {"mode": "resume", "roles": ["BE"], "live": True, "confirm": True}


async def test_only_an_owner_starts_or_stops_a_live_run(client: AsyncClient, session_factory, lab) -> None:
    client.cookies.clear()
    for method, path in (("get", "/v1/platform/benchmark/estimate"), ("post", "/v1/platform/benchmark/runs/stop")):
        assert (await getattr(client, method)(path)).status_code == 401
    await register_user(client, email="recruiter-live@acme.example", organization_name="Acme live")
    assert (await client.get("/v1/platform/benchmark/estimate")).status_code == 404
    assert (await client.post("/v1/platform/benchmark/runs", json=LIVE)).status_code == 404
    assert (await client.post("/v1/platform/benchmark/runs/stop")).status_code == 404

    await _staff(client, session_factory, "op-live@recruiter-ai.example", "operator")
    assert (await client.get("/v1/platform/benchmark/estimate")).status_code == 403
    assert (await client.post("/v1/platform/benchmark/runs", json=LIVE)).status_code == 403
    assert (await client.post("/v1/platform/benchmark/runs/stop")).status_code == 403
    overview = (await client.get("/v1/platform/benchmark")).json()  # operators still read
    assert overview["available"] is True and "live" in overview
    assert lab["commands"] == []


async def test_a_live_run_needs_confirmation_the_key_and_an_eval_database(
    client: AsyncClient, session_factory, lab, app, monkeypatch
) -> None:
    await _staff(client, session_factory, "owner-live1@recruiter-ai.example", "owner")
    r = await client.post("/v1/platform/benchmark/runs", json={**LIVE, "confirm": False})
    assert r.status_code == 422 and "confirm" in r.text

    monkeypatch.setattr(app.state.settings, "gemini_api_key", None)
    r = await client.post("/v1/platform/benchmark/runs", json=LIVE)
    assert r.status_code == 409 and "no GEMINI_API_KEY" in r.text
    overview = (await client.get("/v1/platform/benchmark")).json()
    assert overview["live"]["can_start"] is False and "GEMINI_API_KEY" in overview["live"]["refusal"]
    assert overview["can_start"] is True  # a fake run needs no key
    monkeypatch.setattr(app.state.settings, "gemini_api_key", SecretStr(KEY))

    monkeypatch.delenv("RECRUITER_AI_EVAL_DATABASE_URL")
    r = await client.post("/v1/platform/benchmark/runs", json=LIVE)
    assert r.status_code == 409 and "eval database" in r.text
    assert "eval database" in (await client.get("/v1/platform/benchmark")).json()["live"]["refusal"]
    monkeypatch.setenv("RECRUITER_AI_EVAL_DATABASE_URL", "postgresql+asyncpg://u@h:5432/recruiter_ai_prod")
    r = await client.post("/v1/platform/benchmark/runs", json=LIVE)
    assert r.status_code == 409 and "'eval'" in r.text
    assert lab["commands"] == []


async def test_the_estimate_uses_the_last_live_report_else_the_guide(
    client: AsyncClient, session_factory, lab
) -> None:
    await _clear(session_factory)
    await _staff(client, session_factory, "owner-live2@recruiter-ai.example", "owner")
    est = (await client.get("/v1/platform/benchmark/estimate?mode=both&roles=BE")).json()
    assert est["candidates"] == 11 and est["candidate_runs"] == 22 and est["roles"] == ["BE"]
    assert est["basis"] == "guide"
    assert est["per_candidate"]["resume"] == {"input_tokens": 3000, "output_tokens": 1200, "basis": "guide"}
    assert est["input_tokens"] == (3000 + 3800) * 11 and est["output_tokens"] == (1200 + 1520) * 11
    # gemini-3.5-flash-lite at the server's price table: $0.30 in, $2.50 out per million tokens.
    assert est["cost_usd"] == pytest.approx((74800 * 0.30 + 29920 * 2.50) / 1e6, abs=1e-4)
    assert est["cost_usd_with_retries"] > est["cost_usd"]
    assert est["runs_today"] == 0 and est["per_day"] == 3 and est["refusal"] is None
    no_pairs = (await client.get("/v1/platform/benchmark/estimate?mode=resume&roles=BE&pairs=false")).json()
    assert no_pairs["candidates"] == 10
    assert (await client.get("/v1/platform/benchmark/estimate?roles=XX")).status_code == 422

    live = {"harness": "hire-benchmark-lab", "run_id": "bl-20261220T000000Z-resume-live01", "mode": "resume",
            "model": "live", "mechanics_only": False, "created_at": "2026-12-20T00:00:00+00:00",
            "records": [{"id": "BE-X001", "status": "ok", "llm_usage": {"calls": 3, "input_tokens": 2400,
                                                                        "output_tokens": 600}},
                        {"id": "BE-X002", "status": "ok", "llm_usage": {"calls": 3, "input_tokens": 1600,
                                                                        "output_tokens": 400}},
                        {"id": "BE-X003", "status": "failed", "llm_usage": {"calls": 1, "input_tokens": 99999}}]}  # fmt: skip
    (lab["dir"] / f"{live['run_id']}.json").write_text(json.dumps(live))
    est = (await client.get("/v1/platform/benchmark/estimate?mode=both&roles=BE")).json()
    assert est["per_candidate"]["resume"] == {"input_tokens": 2000, "output_tokens": 500, "basis": "last_live_report",
                                              "run_id": live["run_id"], "measured_candidates": 2}  # fmt: skip
    assert est["per_candidate"]["resume_interview"]["basis"] == "guide" and est["basis"] == "mixed"


async def test_a_live_run_is_audited_stored_and_never_shows_the_key(
    client: AsyncClient, session_factory, lab, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    await _clear(session_factory)
    await _staff(client, session_factory, "owner-live3@recruiter-ai.example", "owner")
    owner_id = (await client.get("/v1/auth/me")).json()["user_id"]
    est = (await client.get("/v1/platform/benchmark/estimate?mode=both&roles=BE")).json()
    r = await client.post("/v1/platform/benchmark/runs", json={**LIVE, "mode": "both"})
    assert r.status_code == 202, r.text
    start = r.json()
    assert start["live"] is True and start["estimate"]["cost_usd"] == est["cost_usd"]
    cmd = lab["commands"][0]
    assert "--live" in cmd and "--fake" not in cmd and cmd[cmd.index("--launch-id") + 1] == start["launch_id"]
    assert not any(KEY in part for part in cmd)

    body = await _until(client, _finished)
    launch = body["launch"]
    assert launch["status"] == "complete_with_failures" and launch["failed"] == 2
    assert len(launch["stored_run_ids"]) == 2 and launch["input_tokens"] == 2 * 2100
    assert launch["output_tokens"] == 2 * 800 and launch["cost_usd"] is not None

    # Only what run.py needs reached the process.
    names = set(json.loads((lab["dir"] / f"env-names-{start['launch_id']}.json").read_text()))
    assert {"GEMINI_API_KEY", "RECRUITER_AI_EVAL_DATABASE_URL", "PYTHONPATH", "LLM_JUDGE_MODEL"} <= names
    forbidden = {"DATABASE_URL", "SECRET_KEY", "RESEND_API_KEY", "SECRET_KEY_FOR_SOMETHING_ELSE", "REDIS_PORT"}
    assert not names & forbidden, names & forbidden

    # Stored automatically, as an upload would be: in Runs and in Compare, failed candidates kept.
    async with session_factory() as db:
        rows = (await db.execute(select(BenchmarkReport).order_by(BenchmarkReport.run_id))).scalars().all()
        events = (await db.execute(select(PlatformAuditEvent).order_by(PlatformAuditEvent.created_at))).scalars().all()
    assert [r.run_id for r in rows] == sorted(launch["stored_run_ids"])
    assert all(str(r.uploaded_by_user_id) == owner_id and r.model == "live" and r.failed == 1 for r in rows)
    assert all(r.report["stored_from"] == "live_run" for r in rows)
    runs = {r["run_id"]: r for r in body["runs"]}
    assert all(runs[i]["source"] == "live_run" for i in launch["stored_run_ids"])
    detail = (await client.get(f"/v1/platform/benchmark/runs/{rows[0].run_id}")).json()
    assert [f["id"] for f in detail["failed_records"]] == ["BE-X002"]
    assert detail["failed_records"][0]["status"] == "failed"
    cmp = await client.get(f"/v1/platform/benchmark/compare?base={rows[0].run_id}&candidate={rows[1].run_id}")
    assert cmp.status_code == 200

    # Audited at start and at the end, with the owner, roles, mode, tokens and the estimate.
    assert [e.action for e in events] == ["benchmark.live_run_started", "benchmark.live_run_finished"]
    started, finished = events
    assert str(started.actor_user_id) == owner_id and str(finished.actor_user_id) == owner_id
    assert started.details["roles"] == ["BE"] and started.details["mode"] == "both"
    assert started.details["estimated_cost_usd"] == est["cost_usd"] and started.details["candidates"] == 11
    assert finished.details["result"] == "complete_with_failures"
    assert finished.details["input_tokens"] == 4200 and finished.details["output_tokens"] == 1600
    assert finished.details["estimated_cost_usd"] == est["cost_usd"] and finished.details["cost_usd_from_tokens"]

    # The key: in no response, no stored report, no audit row, no file the run wrote, no log line.
    texts = [r.text, (await client.get("/v1/platform/benchmark")).text, cmp.text, json.dumps(detail),
             (await client.get(f"/v1/platform/benchmark/runs/{rows[0].run_id}/export")).text,
             (await client.get(f"/v1/platform/benchmark/runs/{rows[0].run_id}/export?format=csv")).text,
             (await client.get("/v1/platform/benchmark/estimate?roles=BE")).text,
             *(json.dumps(row.report) for row in rows), *(json.dumps(e.details) for e in events),
             *(p.read_text() for p in lab["dir"].iterdir() if p.is_file()), caplog.text]  # fmt: skip
    assert all(KEY not in t for t in texts)
    log = (lab["dir"] / f"launch-{start['launch_id']}.log").read_text()
    assert "API key [redacted] not valid" in log  # the line is kept, the key is not
    assert "[redacted]" in detail["failed_records"][0]["error"]


async def test_one_run_at_a_time_across_the_server(client: AsyncClient, session_factory, lab) -> None:
    await _clear(session_factory)
    await _staff(client, session_factory, "owner-live4@recruiter-ai.example", "owner")
    # A run started by another API process: only its lock is visible here.
    other = launches.RunLock(lab["dir"])
    assert other.acquire()
    for payload in (LIVE, {"mode": "resume", "roles": ["BE"]}):
        r = await client.post("/v1/platform/benchmark/runs", json=payload)
        assert r.status_code == 409 and "already in progress" in r.text
    body = (await client.get("/v1/platform/benchmark")).json()
    assert body["can_start"] is False and body["live"]["can_start"] is False
    other.release()
    assert lab["commands"] == []

    # The lock belongs to the run's process, not to this API process's memory.
    (lab["dir"] / "hold").touch()
    assert (await client.post("/v1/platform/benchmark/runs", json=LIVE)).status_code == 202
    benchmark._children.clear()  # as if the API had restarted
    r = await client.post("/v1/platform/benchmark/runs", json={"mode": "resume", "roles": ["BE"]})
    assert r.status_code == 409 and "already in progress" in r.text
    assert launches.lock_held(lab["dir"])
    (lab["dir"] / "hold").unlink()
    body = await _until(client, _finished)  # recorded by the catch-up, since nothing in memory watches it now
    assert body["launch"]["status"] == "complete_with_failures" and len(body["launch"]["stored_run_ids"]) == 1
    assert not launches.lock_held(lab["dir"]) and body["can_start"] is True


async def test_the_daily_cap_on_live_runs(client: AsyncClient, session_factory, lab, app, monkeypatch) -> None:
    await _clear(session_factory)
    monkeypatch.setattr(app.state.settings, "benchmark_live_runs_per_day", 1)
    await _staff(client, session_factory, "owner-live5@recruiter-ai.example", "owner")
    assert (await client.post("/v1/platform/benchmark/runs", json=LIVE)).status_code == 202
    body = await _until(client, _finished)
    assert body["live"]["runs_today"] == 1 and body["live"]["per_day"] == 1
    assert body["live"]["can_start"] is False and "limit of 1 live run is used" in body["live"]["refusal"]
    r = await client.post("/v1/platform/benchmark/runs", json=LIVE)
    assert r.status_code == 409 and "resets at 00:00 UTC" in r.text
    # The cap is on live runs: a fake run still starts.
    assert (await client.post("/v1/platform/benchmark/runs", json={"mode": "resume", "roles": ["BE"]})).status_code == 202
    await _until(client, _finished)
    monkeypatch.setattr(app.state.settings, "benchmark_live_runs_per_day", 0)
    body = (await client.get("/v1/platform/benchmark")).json()
    assert "BENCHMARK_LIVE_RUNS_PER_DAY is 0" in body["live"]["refusal"]
    assert len(lab["commands"]) == 2


async def test_stop_ends_the_run_and_records_it_as_stopped(client: AsyncClient, session_factory, lab) -> None:
    await _clear(session_factory)
    await _staff(client, session_factory, "owner-live6@recruiter-ai.example", "owner")
    assert (await client.post("/v1/platform/benchmark/runs/stop")).status_code == 409  # nothing to stop
    (lab["dir"] / "hold").touch()
    start = (await client.post("/v1/platform/benchmark/runs", json={**LIVE, "mode": "both"})).json()
    body = await _until(client, lambda b: b["launch"] and b["launch"]["parts"])
    assert body["launch"]["status"] == "running" and body["launch"]["total"] == 22
    assert body["launch"]["parts"][0]["status"] == "running"

    r = await client.post("/v1/platform/benchmark/runs/stop")
    assert r.status_code == 200 and r.json() == {"stopping": True, "launch_id": start["launch_id"]}
    body = await _until(client, _finished)
    assert body["launch"]["status"] == "stopped" and body["launch"]["stored_run_ids"] == []
    rows = [r for r in body["runs"] if r.get("launch_id") == start["launch_id"]]
    assert [r["status"] for r in rows] == ["stopped"]
    async with session_factory() as db:
        assert (await db.execute(select(BenchmarkReport))).first() is None
        events = (await db.execute(select(PlatformAuditEvent).order_by(PlatformAuditEvent.created_at))).scalars().all()
    assert [e.action for e in events] == ["benchmark.live_run_started", "benchmark.live_run_finished"]
    assert events[1].details["result"] == "stopped" and events[1].details["stopped_by"]
    assert not launches.lock_held(lab["dir"])


def test_the_child_environment_is_built_from_nothing() -> None:
    class S:
        gemini_api_key = SecretStr(KEY)
        llm_judge_model = "gemini-3.5-flash-lite"

    parent = {"PATH": "/bin", "DATABASE_URL": "postgresql://prod", "SECRET_KEY": "s", "RESEND_API_KEY": "r",
              "GEMINI_API_KEY": "the-parent-one", "AWS_SECRET_ACCESS_KEY": "a"}  # fmt: skip
    fake = launches.child_env(parent, settings=S(), eval_database_url=EVAL_URL, pythonpath="p", live=False)
    assert set(fake) == {"PATH", "LLM_JUDGE_MODEL", "RECRUITER_AI_EVAL_DATABASE_URL", "PYTHONPATH", "PYTHONUNBUFFERED"}
    live = launches.child_env(parent, settings=S(), eval_database_url=EVAL_URL, pythonpath="p", live=True)
    assert live["GEMINI_API_KEY"] == KEY and set(live) - set(fake) == {"GEMINI_API_KEY"}
    assert launches.redact(f"x {KEY} y", KEY) == "x [redacted] y"
    assert launches.redact("short", "abc") == "short"  # too short to be a key: never mangle text with it
    assert Path(launches.launch_path(Path("/r"), "abc")).name == "launch-abc.json"
