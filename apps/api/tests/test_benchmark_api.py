"""D65: the Hire Benchmark Lab's staff view.

- Recruiter AI staff only (404 for customers, 401 signed out), like the rest of /v1/platform.
- Operators read; only an owner may start a run, and only in fake mode.
- A run starts only against a database whose name contains "eval".
- No name or contact detail ever leaves the API: candidates appear by ID.
"""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain.models.user import User
from recruiter_ai.http.routes import benchmark

PASSWORD = "password123"
SECRET_NAME = "Mitali Varma"
SECRET_EMAIL = "mitali.varma17@example.invalid"


def _metric(c, n):
    return {"count": c, "of": n, "rate": c / n if n else None, "wilson95": None, "measured_against": {"draft": n}}


def _report(run_id: str, mode: str, lane: str) -> dict:
    rec = {"id": "PM-X001", "role_code": "PM", "mode": mode, "status": "ok", "error": None, "lane": lane,
           "requirement_states": {"discovery": "supported"}, "evidence": [], "safety": {"messages_not_draft": 0},
           "identity": {"name": SECRET_NAME, "email": SECRET_EMAIL}}  # fmt: skip
    failed = {"id": "PM-X002", "role_code": "PM", "mode": mode, "status": "failed", "error": "provider_error",
              "identity": {"name": SECRET_NAME}}  # fmt: skip
    return {
        "harness": "hire-benchmark-lab", "run_id": run_id, "mode": mode, "model": "fake-lexical",
        "mechanics_only": True, "caveat": "Fake model.", "created_at": "2026-12-21T00:00:00+00:00",
        "dataset": {"version": "bench-v1", "generator_sha256": "x", "candidates": 2, "roles": ["PM"],
                    "includes_pairs": False},
        "provenance": {"git_commit": "abc", "prompt_version": "src-1"},
        "label_leak_check": {"leaked": False}, "identity_check": {"identity_in_judge_input": False},
        "summary": {"failed_candidates": {"count": 1, "ids": ["PM-X002"], "errors": {"PM-X002": "provider_error"}},
                    "label_status": {"draft": 2}, "metrics": {"outcome_agreement": _metric(1, 1)},
                    "by_family": {"Product and Design": {"outcome_agreement": _metric(1, 1)}},
                    "fairness_pairs": []},
        "records": [rec, failed],
    }  # fmt: skip


@pytest.fixture
def reports(tmp_path, monkeypatch):
    monkeypatch.setenv("RECRUITER_AI_BENCHMARK_REPORT_DIR", str(tmp_path))
    monkeypatch.delenv("RECRUITER_AI_EVAL_DATABASE_URL", raising=False)
    for run_id, lane in (("bl-20261221T000000Z-resume-aaaaaa", "1"), ("bl-20261221T000001Z-resume-bbbbbb", "3")):
        (tmp_path / f"{run_id}.json").write_text(json.dumps(_report(run_id, "resume", lane)))
    (tmp_path / "bl-20261221T000002Z-resume-cccccc.progress.json").write_text(
        json.dumps({"run_id": "bl-20261221T000002Z-resume-cccccc", "mode": "resume", "status": "running", "total": 315,
                    "done": 40, "failed": 0, "model": "fake-lexical"}))  # fmt: skip
    yield tmp_path
    for task in list(benchmark._watchers):  # a stand-in process that never ends is watched forever otherwise
        task.cancel()


async def _staff(client, session_factory, email, role):
    await register_user(client, email=email, organization_name=f"{role} HQ", name=role)
    async with session_factory() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one()
        user.platform_role = role
        await db.commit()
    client.cookies.clear()
    assert (await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200


A, B = "bl-20261221T000000Z-resume-aaaaaa", "bl-20261221T000001Z-resume-bbbbbb"
PATHS = (
    "/v1/platform/benchmark",
    f"/v1/platform/benchmark/runs/{A}",
    f"/v1/platform/benchmark/runs/{A}/export",
    f"/v1/platform/benchmark/compare?base={A}&candidate={B}",
)


async def test_customers_never_see_the_benchmark(client: AsyncClient, reports) -> None:
    client.cookies.clear()
    for path in PATHS:
        assert (await client.get(path)).status_code == 401, path
    await register_user(client, email="recruiter@acme.example", organization_name="Acme")
    for path in PATHS:
        r = await client.get(path)
        assert r.status_code == 404, (path, r.status_code)
    assert (await client.post("/v1/platform/benchmark/runs", json={})).status_code == 404


async def test_staff_read_runs_by_id_never_by_name(client: AsyncClient, session_factory, reports) -> None:
    await _staff(client, session_factory, "operator@recruiter-ai.example", "operator")
    overview = (await client.get("/v1/platform/benchmark")).json()
    assert overview["available"] is True
    assert overview["dataset"]["candidates"] == 14 and overview["dataset"]["variants"] == 2
    assert overview["dataset"]["synthetic"] is True and "draft" in overview["dataset"]["labels"]
    statuses = {r["run_id"]: r["status"] for r in overview["runs"]}
    assert statuses["bl-20261221T000000Z-resume-aaaaaa"] == "complete_with_failures"
    assert statuses["bl-20261221T000002Z-resume-cccccc"] == "running"

    run = (await client.get(PATHS[1])).json()
    assert [r["id"] for r in run["failed_records"]] == ["PM-X002"]
    cmp = (await client.get(PATHS[3])).json()
    # PM-X001 is an ideal candidate (label: advance). Lane 1 before, lane 3 after: a loss, shown as one.
    assert cmp["counts"]["newly_wrong"] == 1 and cmp["counts"]["new_false_rejections"] == 1
    assert cmp["counts"]["failed_in_candidate"] == 1
    for path in PATHS:
        body = (await client.get(path)).text
        assert SECRET_NAME not in body and SECRET_EMAIL not in body, path
    csv = (await client.get(PATHS[2] + "?format=csv")).text
    assert csv.startswith("id,role_code,status,lane") and "PM-X001" in csv and SECRET_NAME not in csv
    assert (await client.get("/v1/platform/benchmark/runs/..%2Fsecrets")).status_code == 404


async def test_only_an_owner_starts_and_only_against_an_eval_database(
    client: AsyncClient, session_factory, reports, monkeypatch
) -> None:
    await _staff(client, session_factory, "operator2@recruiter-ai.example", "operator")
    assert (await client.post("/v1/platform/benchmark/runs", json={"mode": "resume"})).status_code == 403

    await _staff(client, session_factory, "owner@recruiter-ai.example", "owner")
    r = await client.post("/v1/platform/benchmark/runs", json={"mode": "resume"})
    assert r.status_code == 409 and "eval database" in r.text
    monkeypatch.setenv("RECRUITER_AI_EVAL_DATABASE_URL", "postgresql+asyncpg://u@h:5432/recruiter_ai_prod")
    r = await client.post("/v1/platform/benchmark/runs", json={"mode": "resume"})
    assert r.status_code == 409 and "'eval'" in r.text
    # A live model cannot be asked for from the browser at all.
    monkeypatch.setenv("RECRUITER_AI_EVAL_DATABASE_URL", "postgresql+asyncpg://u@h:5432/recruiter_ai_eval")
    assert (await client.post("/v1/platform/benchmark/runs", json={"fake": "live"})).status_code == 422
    assert (await client.post("/v1/platform/benchmark/runs", json={"roles": ["XX"]})).status_code == 422

    started: list[dict] = []

    class FakePopen:
        pid = 4242

        def __init__(self, cmd, **kw):
            started.append({"cmd": cmd, "env": kw["env"]})

        def poll(self):
            return None

    monkeypatch.setattr(benchmark.subprocess, "Popen", FakePopen)
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-pass")
    monkeypatch.setattr(benchmark, "_children", {})
    r = await client.post("/v1/platform/benchmark/runs", json={"mode": "resume", "roles": ["BE"]})
    assert r.status_code == 202 and r.json()["live"] is False
    cmd, env = started[0]["cmd"], started[0]["env"]
    assert "--live" not in cmd and cmd[cmd.index("--fake") + 1] == "lexical"
    assert "GEMINI_API_KEY" not in env and "RESEND_API_KEY" not in env
    # One at a time.
    assert (await client.post("/v1/platform/benchmark/runs", json={})).status_code == 409


def test_a_server_without_the_benchmark_files_still_starts(tmp_path) -> None:
    """The production image ships only apps/api/src (no evals/). Importing the
    route there must not fail, and the benchmark must report itself absent."""
    from pathlib import Path

    fake = tmp_path / "app" / "src" / "recruiter_ai" / "http" / "routes" / "benchmark.py"
    fake.parent.mkdir(parents=True)
    fake.touch()
    root = benchmark._find_repo_root(fake)
    assert not (root / "evals" / "benchmark").exists()
    assert benchmark._find_repo_root(Path(benchmark.__file__).resolve()) == benchmark.REPO_ROOT
    assert (benchmark.REPO_ROOT / "evals" / "benchmark").is_dir()  # in a checkout it is found


async def test_overview_says_absent_when_the_files_are_missing(
    client: AsyncClient, session_factory, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(benchmark, "REPO_ROOT", tmp_path)
    await _staff(client, session_factory, "owner3@recruiter-ai.example", "owner")
    body = (await client.get("/v1/platform/benchmark")).json()
    assert body["available"] is False and body["runs"] == [] and body["dataset"] is None
    assert body["can_start"] is False and body["can_upload"] is True


# -- D73: reports uploaded by an owner, readable on the deployed site -------------


def _labelled(run_id: str, lane_c001: str) -> dict:
    rep = _report(run_id, "resume", lane_c001)
    for rec in rep["records"]:
        rec["label"] = {"scenario": "ideal", "family": "product_design", "pair_of": None, "status": "draft",
                        "expected": "advance"}  # fmt: skip
    return rep


async def test_only_an_owner_uploads_and_identity_never_reaches_the_table(
    client: AsyncClient, session_factory, reports
) -> None:
    from recruiter_ai.domain.models.benchmark import BenchmarkReport
    from recruiter_ai.domain.models.platform import PlatformAuditEvent

    body = json.dumps(_labelled("bl-20261221T000009Z-resume-up0001", "1"))
    client.cookies.clear()
    assert (await client.post("/v1/platform/benchmark/reports", content=body)).status_code == 401
    await register_user(client, email="recruiter2@acme.example", organization_name="Acme 2")
    assert (await client.post("/v1/platform/benchmark/reports", content=body)).status_code == 404
    await _staff(client, session_factory, "op4@recruiter-ai.example", "operator")
    assert (await client.post("/v1/platform/benchmark/reports", content=body)).status_code == 403

    await _staff(client, session_factory, "owner4@recruiter-ai.example", "owner")
    r = await client.post("/v1/platform/benchmark/reports", content=body)
    assert r.status_code == 201 and r.json() == {
        "run_id": "bl-20261221T000009Z-resume-up0001",
        "stored": True,
        "candidates": 2,
    }
    assert (await client.post("/v1/platform/benchmark/reports", content=body)).status_code == 409
    async with session_factory() as db:
        row = (await db.execute(select(BenchmarkReport))).scalar_one()
        stored = json.dumps(row.report)
        assert SECRET_NAME not in stored and SECRET_EMAIL not in stored and '"identity"' not in stored
        event = (await db.execute(select(PlatformAuditEvent))).scalars().all()
        assert [e.action for e in event] == ["benchmark.report_uploaded"]


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda r: r.update(harness="something-else"), "not a Hire Benchmark Lab report"),
        (lambda r: r.update(run_id="../../etc"), "run ID"),
        (lambda r: [rec.pop("label") for rec in r["records"]], "predates stored labels"),
        (lambda r: r["records"][0].update(error="contact mitali.varma17@example.invalid"), "contact details"),
    ],
)
async def test_uploads_that_are_refused(client: AsyncClient, session_factory, reports, mutate, message) -> None:
    await _staff(client, session_factory, "owner5@recruiter-ai.example", "owner")
    rep = _labelled("bl-20261221T000010Z-resume-up0002", "1")
    mutate(rep)
    r = await client.post("/v1/platform/benchmark/reports", content=json.dumps(rep))
    assert r.status_code == 422 and message in r.text
    assert (await client.post("/v1/platform/benchmark/reports", content=b"not json")).status_code == 422


async def test_a_deployed_server_shows_uploaded_reports_and_compares_them(
    client: AsyncClient, session_factory, monkeypatch, tmp_path
) -> None:
    """No evals/ and no report files, as in the production image: everything comes from uploads."""
    monkeypatch.setattr(benchmark, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RECRUITER_AI_BENCHMARK_REPORT_DIR", str(tmp_path / "none"))
    monkeypatch.setenv("RECRUITER_AI_EVAL_DATABASE_URL", "postgresql+asyncpg://u@h:5432/recruiter_ai_eval")
    await _staff(client, session_factory, "owner6@recruiter-ai.example", "owner")
    for run_id, lane in (("bl-20261221T000011Z-resume-dep001", "1"), ("bl-20261221T000012Z-resume-dep002", "3")):
        assert (
            await client.post("/v1/platform/benchmark/reports", content=json.dumps(_labelled(run_id, lane)))
        ).status_code == 201

    await _staff(client, session_factory, "op6@recruiter-ai.example", "operator")  # operators read them too
    overview = (await client.get("/v1/platform/benchmark")).json()
    assert overview["available"] is True and overview["dataset"]["roles"][0]["role_code"] == "PM"
    assert {r["source"] for r in overview["runs"]} == {"uploaded"} and len(overview["runs"]) == 2
    assert overview["can_start"] is False and "checkout" in overview["start_refusal"]
    run = (await client.get("/v1/platform/benchmark/runs/bl-20261221T000011Z-resume-dep001")).json()
    assert run["source"] == "uploaded" and [r["id"] for r in run["failed_records"]] == ["PM-X002"]
    cmp = (await client.get(
        "/v1/platform/benchmark/compare?base=bl-20261221T000011Z-resume-dep001&candidate=bl-20261221T000012Z-resume-dep002"
    )).json()  # fmt: skip
    assert cmp["counts"]["new_false_rejections"] == 1 and cmp["new_false_rejections"][0]["id"] == "PM-X001"
    for body in (json.dumps(overview), json.dumps(run), json.dumps(cmp)):
        assert SECRET_NAME not in body and SECRET_EMAIL not in body


async def test_the_benchmark_reports_migration_goes_down_and_up(engine) -> None:
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect

    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "e5b9d2a7c3f1_benchmark_reports.py"
    spec = importlib.util.spec_from_file_location("m", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def check(conn) -> None:
        assert "benchmark_reports" in inspect(conn).get_table_names()
        with Operations.context(MigrationContext.configure(conn)):
            module.downgrade()
            assert "benchmark_reports" not in inspect(conn).get_table_names()
            module.upgrade()
        assert "benchmark_reports" in inspect(conn).get_table_names()

    async with engine.connect() as conn:
        tx = await conn.begin()
        try:
            await conn.run_sync(check)
        finally:
            await tx.rollback()
