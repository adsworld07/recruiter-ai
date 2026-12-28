"""Twin Lab J0 baseline runner.

Runs synthetic hiring cases through the REAL candidate pipeline
(`process_candidate_job`: parse -> understand -> extract -> judge ->
deterministic eligibility -> lane) against a dedicated evaluation database,
and writes one JSON record per run plus a summary.

Safety (decisions D14, D15):
- Requires RECRUITER_AI_EVAL_DATABASE_URL whose database name contains "eval".
  Each run creates its own synthetic organization; nothing is truncated.
- Never reads a .env file. The email key is forced off, so no email can be
  sent (and since T4 the pipeline never queues email without approval).
- `--live` uses the real model provider and needs GEMINI_API_KEY in the
  environment. Without `--live`, a scripted fake provider is used: that mode
  only checks the harness mechanics and says nothing about quality.
- Cases are synthetic. Real resumes are not allowed here (D14).

Usage (from the repo root):
  RECRUITER_AI_EVAL_DATABASE_URL=postgresql+asyncpg://user@host:5432/recruiter_ai_eval \\
  apps/api/.venv/bin/python -m evals.twinlab.run --cases evals/cases/j0 --runs 3 [--live]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[2]
API_SRC = REPO_ROOT / "apps" / "api" / "src"

# Files whose content defines the prompts and decision rules under test. Their
# hash stands in for a prompt version until prompts are versioned (G-12).
PIPELINE_SOURCES = [
    "apps/api/src/recruiter_ai/twin/runtime.py",
    "apps/api/src/recruiter_ai/agents/shortlisting.py",
    "apps/api/src/recruiter_ai/agents/investigation.py",
    "apps/api/src/recruiter_ai/intelligence/eligibility.py",
    "apps/api/src/recruiter_ai/intelligence/verifier.py",
    "apps/api/src/recruiter_ai/llm/schemas.py",
    "apps/api/src/recruiter_ai/llm/config.py",
]


def _configure_environment(database_url: str, upload_dir: str, live: bool) -> None:
    """Must run before any recruiter_ai import that reads settings."""
    os.environ["APP_ENV"] = "development"
    os.environ["DATABASE_URL"] = database_url
    os.environ["STORAGE_BACKEND"] = "local"
    os.environ["UPLOAD_DIR"] = upload_dir
    os.environ.pop("RESEND_API_KEY", None)
    if not live:
        os.environ.pop("GEMINI_API_KEY", None)
    if str(API_SRC) not in sys.path:
        sys.path.insert(0, str(API_SRC))
    from recruiter_ai.infra.settings import Settings, get_settings

    Settings.model_config["env_file"] = None
    get_settings.cache_clear()


def check_database_url(url: str | None) -> str:
    if not url:
        raise SystemExit("Set RECRUITER_AI_EVAL_DATABASE_URL to a dedicated evaluation database.")
    db_name = url.rsplit("/", 1)[-1].split("?", 1)[0]
    if "eval" not in db_name:
        raise SystemExit(f'Refusing to run: database name "{db_name}" must contain "eval".')
    return url


def load_cases(directory: Path) -> dict[str, dict[str, Any]]:
    import yaml

    cases: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob("*.yaml")):
        case = yaml.safe_load(path.read_text())
        missing = {"id", "category", "role", "resume", "gold"} - case.keys()
        if missing:
            raise SystemExit(f"{path.name}: missing {sorted(missing)}")
        if case["id"] in cases:
            raise SystemExit(f"duplicate case id {case['id']}")
        keys = [r["key"] for r in case["role"]["requirements"]]
        unknown = set(case["gold"].get("requirement_states", {})) - set(keys)
        if unknown:
            raise SystemExit(f"{path.name}: gold references unknown requirement keys {sorted(unknown)}")
        cases[case["id"]] = case
    if not cases:
        raise SystemExit(f"No cases found in {directory}")
    return cases


def resume_docx(text: str) -> bytes:
    from docx import Document

    document = Document()
    for line in text.strip().splitlines():
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def provenance() -> dict[str, Any]:
    digest = hashlib.sha256()
    for rel in PIPELINE_SOURCES:
        digest.update(rel.encode())
        digest.update((REPO_ROOT / rel).read_bytes())
    try:
        commit = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(["git", "-C", str(REPO_ROOT), "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
        )
    except Exception:
        commit, dirty = "unknown", True
    return {"git_commit": commit, "git_dirty": dirty, "pipeline_source_sha256": digest.hexdigest()[:16]}


def fake_gateway(settings):
    """Scripted provider: exercises the harness only, never measures quality."""
    import json as _json

    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    class ScriptedFake(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            outputs = {
                "ExtractResult": {"spans": [], "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": "fake"},
                "SynthesizeResult": {"decision_type": "needs_investigation", "reason": "fake", "next_action": "review"},
                "PlanInvestigationResult": {"investigate": False, "reason": "fake"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "fake"},
                "SemanticChunkingResult": {"chunks": []},
            }
            return _json.dumps(outputs.get(schema_name, {}))

    return build_gateway(settings, {"gemini": ScriptedFake("gemini", {})})


async def run_case(session_factory, llm, embeddings, case: dict[str, Any], run_index: int) -> dict[str, Any]:
    from sqlalchemy import select

    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.models.user import Membership, User
    from recruiter_ai.domain.repositories import TenantRepository
    from recruiter_ai.infra.storage import store_file
    from recruiter_ai.twin.runtime import process_candidate_job

    role = case["role"]
    tag = uuid4().hex[:8]
    async with session_factory() as session:
        org = Organization(id=uuid4(), name=f"j0-eval {case['id']} #{run_index} {tag}")
        user = User(id=uuid4(), email=f"j0-{tag}@eval.invalid", password_hash="!", name="J0 Evaluator")
        session.add_all([org, user])
        await session.flush()
        session.add(Membership(organization_id=org.id, user_id=user.id, role="owner"))
        goal = HiringGoal(
            id=uuid4(), organization_id=org.id, created_by=user.id, title=role["title"],
            description_raw=role.get("description", role["title"]), status="published",
        )
        session.add(goal)
        await session.flush()
        session.add(Role(
            id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id,
            function_label=role.get("function_label"), function_confidence=role.get("function_confidence", "known"),
        ))
        key_to_req: dict[str, Any] = {}
        for req in role["requirements"]:
            row = Requirement(
                id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, version=1,
                name=req["name"], description=req.get("description", req["name"]),
                importance=req["importance"], type=req.get("type", "skill"),
                source="recruiter", confirmation_state="confirmed",
            )
            session.add(row)
            key_to_req[req["key"]] = row
        cand = Candidate(id=uuid4(), organization_id=org.id, name=f"J0 Candidate {tag}", email=None, source="manual")
        session.add(cand)
        await session.flush()
        app = CandidateApplication(
            id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, candidate_id=cand.id, stage="applied", source="manual"
        )
        session.add(app)
        await session.flush()
        content = resume_docx(case["resume"])
        sha = hashlib.sha256(content + tag.encode()).hexdigest()
        key = await store_file(sha, content, organization_id=org.id)
        artifact = ResumeArtifact(
            id=uuid4(), organization_id=org.id, candidate_id=cand.id, application_id=app.id, s3_key=key,
            content_sha256=sha, file_name="resume.docx",
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", parse_status="pending",
        )
        session.add(artifact)
        await session.flush()
        job = CandidateProcessingJob(
            id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, application_id=app.id,
            resume_artifact_id=artifact.id, status="queued", current_stage="received",
        )
        session.add(job)
        await session.commit()
        ids = {"org": org.id, "app": app.id, "job": job.id, "artifact": artifact.id}
        req_id_to_key = {row.id: k for k, row in key_to_req.items()}

    record: dict[str, Any] = {"case_id": case["id"], "run": run_index, "error": None}
    started = datetime.now(UTC)
    # Behave like the worker: a transient provider error (arq Retry) is retried
    # after its backoff, up to the job's retry budget. Retries are counted.
    from arq import Retry

    from recruiter_ai.domain.job_policy import MAX_JOB_ATTEMPTS

    record["provider_retries"] = 0
    for _attempt in range(MAX_JOB_ATTEMPTS):
        try:
            await process_candidate_job(session_factory, llm, embeddings, ids["job"], arq_pool=None)
            break
        except Retry as retry:
            record["provider_retries"] += 1
            delay = getattr(retry, "defer_score", None)
            await asyncio.sleep(min(max((delay or 15_000) / 1000, 1), 120))
        except Exception as exc:  # recorded, never hidden
            record["error"] = f"{type(exc).__name__}: {exc}"[:500]
            break
    else:
        record["error"] = f"retry budget exhausted after {record['provider_retries']} provider retries"
    record["seconds"] = round((datetime.now(UTC) - started).total_seconds(), 2)

    async with session_factory() as session:
        repo = TenantRepository(session, ids["org"])
        job = await session.get(CandidateProcessingJob, ids["job"])
        app = await session.get(CandidateApplication, ids["app"])
        artifact = await session.get(ResumeArtifact, ids["artifact"])
        decision = await session.get(Decision, app.current_decision_id) if app.current_decision_id else None
        judgments = await repo.get_judgments(ids["app"])
        evidence = (await session.execute(
            select(CandidateEvidence).where(CandidateEvidence.application_id == ids["app"])
        )).scalars().all()
        run = await session.get(TwinRun, job.twin_run_id) if job.twin_run_id else None

        from evals.twinlab.metrics import normalize_ws

        original = normalize_ws(artifact.extracted_text or "")
        record.update({
            "job_status": job.status,
            "job_error": job.last_error_detail,
            "lane": decision.lane if decision else None,
            "decision_type": decision.decision_type if decision else None,
            "eligibility": app.eligibility_status,
            "function_state": decision.function_state if decision else None,
            "requirement_count": len(role["requirements"]),
            "requirement_states": {k: None for k in key_to_req} | {
                req_id_to_key[j.requirement_id]: j.state for j in judgments if j.requirement_id in req_id_to_key
            },
            "evidence": [
                {
                    "requirement_key": req_id_to_key.get(e.requirement_id),
                    "type": e.evidence_type,
                    "state": e.state,
                    "verified": e.verified,
                    "in_original_text": normalize_ws(e.verbatim_text) in original if e.verbatim_text else False,
                    "text": e.verbatim_text[:300],
                }
                for e in evidence
            ],
            "models": sorted({
                f"{(s.get('trace') or {}).get('provider')}/{(s.get('trace') or {}).get('model')}"
                for s in (run.steps if run else []) if s.get("trace")
            }),
            "model_config_version": run.model_config_version if run else None,
            "prompt_version": run.prompt_version if run else None,
            # J1 identity diagnostics from the judge step: how many requirements
            # the model actually judged vs. synthesized NOT_ASSESSABLE.
            "identity": next(
                (s.get("identity") for s in (run.steps if run else []) if s.get("type") == "judge" and s.get("identity")),
                None,
            ),
        })
        # T14: per-candidate model usage from the llm_calls ledger.
        from recruiter_ai.domain.models.llm_call import LLMCall

        calls = (await session.execute(
            select(LLMCall).where(LLMCall.processing_job_id == ids["job"])
        )).scalars().all()
        record["llm_usage"] = {
            "calls": len(calls),
            "failed_calls": sum(1 for c in calls if c.status != "ok"),
            "input_tokens": sum(c.input_tokens or 0 for c in calls),
            "output_tokens": sum(c.output_tokens or 0 for c in calls),
            "model_seconds": round(sum(c.latency_ms for c in calls) / 1000, 2),
            "models_reported": sorted({c.model_reported for c in calls if c.model_reported}),
        }
        if record["error"] is None and job.status == "failed":
            record["error"] = f"job failed: {job.last_error_code}: {job.last_error_detail}"[:500]
    return record


async def main_async(args: argparse.Namespace) -> Path:
    database_url = check_database_url(os.environ.get("RECRUITER_AI_EVAL_DATABASE_URL"))
    if args.live and not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("--live needs GEMINI_API_KEY in the environment (it is never read from .env).")
    upload_dir = tempfile.mkdtemp(prefix="twinlab-j0-")
    _configure_environment(database_url, upload_dir, args.live)

    from recruiter_ai.infra.db import create_engine, create_session_factory
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider, build_embedding_gateway
    from recruiter_ai.infra.settings import get_settings

    settings = get_settings()
    assert settings.resend_api_key is None
    import logging

    logging.disable(logging.INFO)  # keep pipeline logs out of the report output
    cases = load_cases(Path(args.cases))
    if args.only:
        cases = {k: v for k, v in cases.items() if k in set(args.only.split(","))}

    engine = create_engine(settings, null_pool=True)
    session_factory = create_session_factory(engine)
    from recruiter_ai.llm.calls import LLMCallRecorder

    if args.live:
        from recruiter_ai.llm.gateway import build_gateway

        llm = build_gateway(settings, session_factory=session_factory)
        embeddings = build_embedding_gateway(settings)
    else:
        llm = fake_gateway(settings)
        llm.recorder = LLMCallRecorder(session_factory)
        embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    # Provenance is taken BEFORE the run: the code that runs is the code
    # imported now, even if the working tree changes while the run is going.
    started_provenance = provenance()
    records: list[dict[str, Any]] = []
    try:
        for case in cases.values():
            for run_index in range(1, args.runs + 1):
                record = await run_case(session_factory, llm, embeddings, case, run_index)
                records.append(record)
                print(f"{case['id']} run {run_index}: lane={record.get('lane')} error={record.get('error')}", flush=True)
    finally:
        await engine.dispose()

    from evals.twinlab.metrics import summarize

    report = {
        "harness": "twinlab-j0",
        "mode": "live" if args.live else "fake (mechanics only; not a quality measurement)",
        "created_at": datetime.now(UTC).isoformat(),
        "provenance": started_provenance,
        "llm_config": {
            "version": llm.config.version,
            "assignments": {str(k): v.model_dump(mode="json") for k, v in llm.config.assignments.items()},
        },
        "corpus": {"directory": args.cases, "cases": len(cases), "runs_per_case": args.runs,
                   "labels_status": sorted({c.get("labels_status", "unspecified") for c in cases.values()})},
        "caveat": "Synthetic corpus. Describes this corpus only; not statistically significant and not customer-level accuracy (D14).",
        "summary": summarize(records, cases),
        "usage": usage_summary(records),
        "records": records,
    }
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"j0-{'live' if args.live else 'fake'}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report["summary"], indent=2))
    print(f"report: {out}")
    return out


def usage_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Token and time totals (T14). Cost = tokens x the provider's published
    price for the configured model; prices are not stored in code."""
    usages = [r.get("llm_usage") or {} for r in records]
    n = len(usages) or 1
    totals = {k: sum(u.get(k, 0) for u in usages) for k in ("calls", "failed_calls", "input_tokens", "output_tokens")}
    totals["model_seconds"] = round(sum(u.get("model_seconds", 0) for u in usages), 2)
    return {
        "candidates": len(usages),
        "totals": totals,
        "per_candidate_mean": {k: round(v / n, 1) for k, v in totals.items()},
        "wall_seconds_per_candidate_mean": round(sum(r.get("seconds", 0) for r in records) / n, 2),
        "models_reported": sorted({m for u in usages for m in u.get("models_reported", [])}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", default=str(REPO_ROOT / "evals" / "cases" / "j0"))
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--live", action="store_true", help="use the real model provider (costs money)")
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--out", default=str(REPO_ROOT / "evals" / "reports"))
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
