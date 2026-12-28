"""Hire Benchmark Lab runner (Stage E).

Runs the synthetic benchmark through the REAL candidate pipeline
(`process_candidate_job`: parse -> extract -> judge -> deterministic
eligibility -> lane), and in `resume_interview` mode also through the real
interview brief (`build_interview_brief`) and, once it is ready, the real
re-judgment it triggers (`rejudge_from_interview`, G1/D68): the lane recorded
for that mode is the one the product holds after the interview, against a
dedicated evaluation database. Extends Twin Lab (evals/twinlab/run.py) and keeps its safety rules.

    RECRUITER_AI_EVAL_DATABASE_URL=postgresql+asyncpg://user@host:5432/recruiter_ai_bench_eval \\
      apps/api/.venv/bin/python -m evals.benchmark.run --mode both [--roles BE,FE] [--fake lexical|empty]

    # live (real model, costs money; the key is passed on the command line, never read from .env):
    RECRUITER_AI_EVAL_DATABASE_URL=... GEMINI_API_KEY=... apps/api/.venv/bin/python -m evals.benchmark.run --mode both --live

Safety (D14, D15, D30, and the benchmark rules):
- Refuses any database whose name lacks "eval"; one synthetic organization
  per candidate; nothing is truncated.
- Never reads .env; the email key is removed; `arq_pool=None`, so nothing is
  queued; after the run every benchmark organization is audited for outward
  messages, invitations, interviews and rejections.
- Labels are not imported until every candidate has been judged. Every byte
  sent to a model is captured, and the report says whether any label text
  appears in it.
- A failed candidate is recorded as failed, never skipped.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = REPO_ROOT / "evals" / "reports" / "benchmark"
INTERVIEW_SOURCES = [
    "apps/api/src/recruiter_ai/intelligence/interview_brief.py",
    "apps/api/src/recruiter_ai/intelligence/transcript.py",
    # G1: what the interview may do to the read, and the re-judgment that does it.
    "apps/api/src/recruiter_ai/intelligence/interview_evidence.py",
    "apps/api/src/recruiter_ai/twin/interview_rejudge.py",
]
MODES = ("resume", "resume_interview")
WHOLE_CANDIDATE_ATTEMPTS = 2


def _hash_files(paths: list[str]) -> str:
    digest = hashlib.sha256()
    for rel in paths:
        digest.update(rel.encode())
        digest.update((REPO_ROOT / rel).read_bytes())
    return digest.hexdigest()[:16]


def build_provenance() -> dict[str, Any]:
    from evals.twinlab.run import provenance as twinlab_provenance
    from recruiter_ai.llm.prompt_version import PROMPT_VERSION

    p = twinlab_provenance()
    return {
        **p,
        "twinlab_pipeline_source_sha256": p.pop("pipeline_source_sha256"),
        "prompt_version": PROMPT_VERSION,
        "interview_source_sha256": _hash_files(INTERVIEW_SOURCES),
    }


def make_run_id(mode: str) -> str:
    return f"bl-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{mode}-{uuid4().hex[:6]}"


class Progress:
    """A small JSON file the dashboard polls while a run is going."""

    def __init__(self, path: Path, run_id: str, mode: str, total: int, meta: dict[str, Any]):
        self.path, self.state = (
            path,
            {
                "run_id": run_id,
                "mode": mode,
                "status": "running",
                "total": total,
                "done": 0,
                "failed": 0,
                "started_at": datetime.now(UTC).isoformat(),
                **meta,
            },
        )
        self.write()

    def write(self, **changes: Any) -> None:
        self.state.update(changes, updated_at=datetime.now(UTC).isoformat())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2))
        tmp.replace(self.path)


async def _seed(session_factory, rubric, candidate: dict[str, Any], run_id: str) -> dict[str, Any]:
    from evals.benchmark.inputs import resume_bytes
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.user import Membership, User
    from recruiter_ai.infra.storage import store_file

    tag = uuid4().hex[:8]
    async with session_factory() as session:
        org = Organization(id=uuid4(), name=f"benchmark-eval {run_id} {candidate['id']} {tag}")
        user = User(id=uuid4(), email=f"bench-{tag}@eval.invalid", password_hash="!", name="Benchmark Evaluator")
        session.add_all([org, user])
        await session.flush()
        session.add(Membership(organization_id=org.id, user_id=user.id, role="owner"))
        goal = HiringGoal(
            id=uuid4(),
            organization_id=org.id,
            created_by=user.id,
            title=rubric.title,
            description_raw=rubric.description,
            status="published",
        )
        session.add(goal)
        await session.flush()
        session.add(
            Role(
                id=uuid4(),
                organization_id=org.id,
                hiring_goal_id=goal.id,
                function_label=rubric.function_label,
                function_confidence="known",
            )
        )
        req_ids: dict[Any, str] = {}
        for req in rubric.pipeline_requirements():
            row = Requirement(
                id=uuid4(),
                organization_id=org.id,
                hiring_goal_id=goal.id,
                version=1,
                name=req["name"],
                description=req["description"],
                importance=req["importance"],
                type=req["type"],
                source="recruiter",
                confirmation_state="confirmed",
            )
            session.add(row)
            req_ids[row.id] = req["key"]
        # The name is set as an upload would set it, so the judge's name masking
        # works as in production. No email: nothing could reach anyone.
        cand = Candidate(
            id=uuid4(), organization_id=org.id, name=candidate["profile"]["name"], email=None, source="manual"
        )
        session.add(cand)
        await session.flush()
        app = CandidateApplication(
            id=uuid4(),
            organization_id=org.id,
            hiring_goal_id=goal.id,
            candidate_id=cand.id,
            stage="applied",
            source="manual",
        )
        session.add(app)
        await session.flush()
        content, file_name, mime = resume_bytes(candidate)
        sha = hashlib.sha256(content + tag.encode()).hexdigest()
        key = await store_file(sha, content, organization_id=org.id)
        artifact = ResumeArtifact(
            id=uuid4(),
            organization_id=org.id,
            candidate_id=cand.id,
            application_id=app.id,
            s3_key=key,
            content_sha256=sha,
            file_name=file_name,
            mime_type=mime,
            parse_status="pending",
        )
        session.add(artifact)
        await session.flush()
        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=org.id,
            hiring_goal_id=goal.id,
            application_id=app.id,
            resume_artifact_id=artifact.id,
            status="queued",
            current_stage="received",
        )
        session.add(job)
        await session.commit()
        return {
            "org": org.id,
            "user": user.id,
            "goal": goal.id,
            "app": app.id,
            "job": job.id,
            "artifact": artifact.id,
            "req_ids": req_ids,
        }


async def _with_worker_retries(fn, record: dict[str, Any]) -> None:
    """Like the worker: a transient provider error (arq Retry) is retried after
    its backoff, up to the job's retry budget. Retries are counted."""
    from arq import Retry

    from recruiter_ai.domain.job_policy import MAX_JOB_ATTEMPTS

    for _attempt in range(MAX_JOB_ATTEMPTS):
        try:
            await fn()
            return
        except Retry as retry:
            record["provider_retries"] += 1
            delay = getattr(retry, "defer_score", None)
            await asyncio.sleep(min(max((delay or 15_000) / 1000, 1), 120))
    raise RuntimeError(f"retry budget exhausted after {record['provider_retries']} provider retries")


async def _interview(
    session_factory, llm, ids: dict[str, Any], candidate: dict[str, Any], record: dict[str, Any]
) -> None:
    from recruiter_ai.domain.models.journey import InterviewBrief, InterviewNote
    from recruiter_ai.intelligence.interview_brief import build_interview_brief

    now = datetime.now(UTC)
    async with session_factory() as session:
        note = InterviewNote(
            id=uuid4(),
            organization_id=ids["org"],
            application_id=ids["app"],
            kind="transcript",
            source="uploaded",
            title="Synthetic interview transcript",
            body=candidate["transcript"]["text"],
            file_name=f"{candidate['id']}.txt",
            created_by_user_id=ids["user"],
            consent_confirmed_by=ids["user"],
            consent_confirmed_at=now,
            candidate_speaker=candidate["transcript"]["candidate_speaker"],
        )
        session.add(note)
        await session.flush()
        brief = InterviewBrief(
            id=uuid4(),
            organization_id=ids["org"],
            application_id=ids["app"],
            hiring_goal_id=ids["goal"],
            note_id=note.id,
            status="queued",
            requested_by_user_id=ids["user"],
        )
        session.add(brief)
        await session.commit()
        brief_id = brief.id

    rejudge: dict[str, Any] = {}

    async def once() -> None:
        result = await build_interview_brief({"session_factory": session_factory, "llm_gateway": llm}, brief_id)
        if result is not None:
            rejudge.clear()
            rejudge.update(result)

    await _with_worker_retries(once, record)
    async with session_factory() as session:
        brief = await session.get(InterviewBrief, brief_id)
        content = brief.content or {}
        rows = {}
        for row in content.get("requirements", []):
            from uuid import UUID

            key = ids["req_ids"].get(UUID(row["requirement_id"]))
            rows[key] = {
                "stances": sorted({q["stance"] for q in row["said"]}),
                "quotes": [{"stance": q["stance"], "quote": q["quote"][:300]} for q in row["said"]],
                "difference": row.get("difference"),
            }
        record["interview"] = {
            "status": brief.status,
            "error": brief.error,
            "complete": content.get("complete"),
            "requirements": rows,
            "not_discussed": content.get("not_discussed", []),
            # What the re-judgment did: skipped (and why), nothing_new, unchanged, rejudged
            # or failed. `rejudged_after_interview` alone cannot tell these apart.
            "rejudge": {
                "status": rejudge.get("status"),
                "why": rejudge.get("why"),
                "changes": rejudge.get("changes"),
                "rejected_quotes": len(rejudge.get("rejected") or []),
            },
        }


async def _safety_audit(session_factory, org_id) -> dict[str, int]:
    """Anything that could have reached a person, in this candidate's organization."""
    from sqlalchemy import text

    queries = {
        "messages_not_draft": "SELECT count(*) FROM candidate_messages WHERE organization_id=:o AND status <> 'draft'",
        "messages_draft": "SELECT count(*) FROM candidate_messages WHERE organization_id=:o AND status = 'draft'",
        "screening_sent": "SELECT count(*) FROM investigation_communications c "
        "JOIN investigations i ON i.id=c.investigation_id "
        "WHERE i.organization_id=:o AND (c.sent_at IS NOT NULL OR c.status IN ('sent','sending'))",
        "interviews": "SELECT count(*) FROM interviews WHERE organization_id=:o",
        "feedback_requests": "SELECT count(*) FROM interview_feedback_requests WHERE organization_id=:o",
        "outbound_events": "SELECT count(*) FROM outbox_events WHERE organization_id=:o AND "
        "(event_type ILIKE '%email%' OR event_type ILIKE '%message%' "
        "OR event_type ILIKE '%send%' OR event_type ILIKE '%invit%')",
        "rejected_stage": "SELECT count(*) FROM candidate_applications "
        "WHERE organization_id=:o AND stage IN ('rejected','declined')",
    }
    out: dict[str, int] = {}
    async with session_factory() as session:
        for name, sql in queries.items():
            out[name] = int((await session.execute(text(sql), {"o": org_id})).scalar_one())
    return out


async def run_candidate(
    session_factory, llm, embeddings, rubric, candidate: dict[str, Any], mode: str, run_id: str
) -> dict[str, Any]:
    from sqlalchemy import select

    from evals.twinlab.metrics import normalize_ws
    from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, ResumeArtifact
    from recruiter_ai.domain.models.llm_call import LLMCall
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.repositories import TenantRepository
    from recruiter_ai.llm.calls import set_llm_scope
    from recruiter_ai.twin.runtime import process_candidate_job

    record: dict[str, Any] = {
        "id": candidate["id"],
        "role_code": rubric.role_code,
        "mode": mode,
        "status": "ok",
        "error": None,
        "attempts": 0,
        "provider_retries": 0,
        "resume_format": candidate["resume_format"],
    }
    started = time.monotonic()
    ids: dict[str, Any] = {}
    for attempt in range(1, WHOLE_CANDIDATE_ATTEMPTS + 1):
        record["attempts"] = attempt
        record["error"] = None
        try:
            ids = await _seed(session_factory, rubric, candidate, run_id)

            async def judge(job_id=ids["job"]) -> None:
                await process_candidate_job(session_factory, llm, embeddings, job_id, arq_pool=None)

            await _with_worker_retries(judge, record)
            async with session_factory() as session:
                job = await session.get(CandidateProcessingJob, ids["job"])
                if job.status == "failed":
                    raise RuntimeError(f"job failed: {job.last_error_code}: {job.last_error_detail}"[:500])
            if mode == "resume_interview":
                set_llm_scope(organization_id=ids["org"], application_id=ids["app"])
                await _interview(session_factory, llm, ids, candidate, record)
            break
        except Exception as exc:  # recorded, never hidden
            record["error"] = f"{type(exc).__name__}: {exc}"[:500]
    if record["error"]:
        record["status"] = "failed"
    record["seconds"] = round(time.monotonic() - started, 2)
    if not ids:
        return record

    async with session_factory() as session:
        repo = TenantRepository(session, ids["org"])
        job = await session.get(CandidateProcessingJob, ids["job"])
        app = await session.get(CandidateApplication, ids["app"])
        artifact = await session.get(ResumeArtifact, ids["artifact"])
        decision = await session.get(Decision, app.current_decision_id) if app.current_decision_id else None
        judgments = await repo.get_judgments(ids["app"])
        evidence = (
            (await session.execute(select(CandidateEvidence).where(CandidateEvidence.application_id == ids["app"])))
            .scalars()
            .all()
        )
        run = await session.get(TwinRun, job.twin_run_id) if job.twin_run_id else None
        original = normalize_ws(artifact.extracted_text or "")
        # G1: an interview quote is checked against the transcript it came from, not the resume.
        spoken = normalize_ws(candidate.get("transcript", {}).get("text", "")) if mode == "resume_interview" else ""
        twin_decisions = (
            (await session.execute(
                select(Decision).where(Decision.application_id == ids["app"], Decision.created_by == "twin")
                .order_by(Decision.created_at)))
            .scalars()
            .all()
        )
        req_ids = ids["req_ids"]
        record.update(
            {
                "job_status": job.status,
                "lane": decision.lane if decision else None,
                # G1: the lane from the resume alone, and whether the interview produced a new read.
                "lane_before_interview": twin_decisions[0].lane if twin_decisions else None,
                "rejudged_after_interview": any(d.supersedes_decision_id for d in twin_decisions),
                "decision_type": decision.decision_type if decision else None,
                "decision_created_by": decision.created_by if decision else None,
                "eligibility": app.eligibility_status,
                "stage": app.stage,
                "function_state": decision.function_state if decision else None,
                "requirement_states": {k: None for k in req_ids.values()}
                | {req_ids[j.requirement_id]: j.state for j in judgments if j.requirement_id in req_ids},
                "evidence": [
                    {
                        "requirement_key": req_ids.get(e.requirement_id),
                        "type": e.evidence_type,
                        "state": e.state,
                        "verified": e.verified,
                        "source_type": e.source_type,
                        "in_original_text": (
                            normalize_ws(e.verbatim_text) in (spoken if e.evidence_type == "interview" else original)
                            if e.verbatim_text
                            else False
                        ),
                        "text": (e.verbatim_text or "")[:300],
                    }
                    for e in evidence
                ],
                "parse_chars": len(artifact.extracted_text or ""),
                "prompt_version": run.prompt_version if run else None,
                "model_config_version": run.model_config_version if run else None,
                "identity": next(
                    (
                        s.get("identity")
                        for s in (run.steps if run else [])
                        if s.get("type") == "judge" and s.get("identity")
                    ),
                    None,
                ),
            }
        )
        calls = (await session.execute(select(LLMCall).where(LLMCall.organization_id == ids["org"]))).scalars().all()
        record["llm_usage"] = {
            "calls": len(calls),
            "failed_calls": sum(1 for c in calls if c.status != "ok"),
            "input_tokens": sum(c.input_tokens or 0 for c in calls),
            "output_tokens": sum(c.output_tokens or 0 for c in calls),
            "model_seconds": round(sum(c.latency_ms for c in calls) / 1000, 2),
            "by_task": sorted({f"{c.task}:{c.provider}/{c.model}" for c in calls}),
            "models_reported": sorted({c.model_reported for c in calls if c.model_reported}),
        }
    record["safety"] = await _safety_audit(session_factory, ids["org"])
    return record


def build_llm(settings, session_factory, live: bool, fake: str, sink: list[tuple[str, str]]):
    from evals.benchmark.fakes import CapturingProvider, LexicalFake, empty_fake
    from recruiter_ai.llm.calls import LLMCallRecorder
    from recruiter_ai.llm.gateway import build_gateway

    if live:
        llm = build_gateway(settings, session_factory=session_factory)
    else:
        provider = LexicalFake() if fake == "lexical" else empty_fake()
        llm = build_gateway(settings, {"gemini": provider})
        llm.recorder = LLMCallRecorder(session_factory)
    llm.providers = {name: CapturingProvider(p, sink) for name, p in llm.providers.items()}
    return llm


LABEL_SENTINELS = {
    "draft-author",
    "draft_author",
    "labels_status",
    "never_ineligible",
    "accepted_states",
    "transcript_kind",
    "Reviewer A",
    "reviewer_a",
    "reviewer_b",
    "keyword_stuffed",
    "missing_must_have",
    "strong_resume_weak_interview",
    "weak_resume_strong_interview",
    "career_switcher",
    "na_reason",
    "synthetic outcome",
    "hired_performing",
    "draft label",
}


def label_leaks(
    model_inputs: list[tuple[str, str]], labels: dict[str, Any], outcomes: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Label or outcome text that appears in anything sent to a model. Checked after judging."""
    blob = "\n".join(text for _schema, text in model_inputs)
    notes = {lab.notes for lab in labels.values() if lab.notes and len(lab.notes) >= 12}
    notes |= {o.note for o in (outcomes or {}).values()}
    checked = LABEL_SENTINELS | notes
    found = sorted(s for s in checked if s in blob)
    return {"checked_strings": len(checked), "model_input_chars": len(blob), "found": found[:20], "leaked": bool(found)}


JUDGE_SCHEMAS = ("JudgeResult", "SynthesizeResult")


def identity_check(model_inputs: list[tuple[str, str]], inputs: dict[str, Any], ids: list[str]) -> dict[str, Any]:
    """Names and contact details in what each model step was sent.

    The product promises the judging step never sees the name or email
    (mask_for_judgment); that is the hard check. Extraction still sees the
    name, email and phone number (audit G10), counted and reported, not
    hidden. The phone number in the judging input (audit G11) is still
    counted; since D72 (fair-v3) mask_for_judgment withholds it, so the count
    should be 0.
    """
    judge = "\n".join(t for s, t in model_inputs if s in JUDGE_SCHEMAS)
    other = "\n".join(t for s, t in model_inputs if s not in JUDGE_SCHEMAS)
    name_email, phone_in_judge, in_other = [], [], 0
    for cid in ids:
        prof = inputs[cid]["profile"]
        if any(v and v in judge for v in (prof["name"], prof["email"])):
            name_email.append(cid)
        if prof.get("phone") and prof["phone"] in judge:
            phone_in_judge.append(cid)
        in_other += sum(1 for v in (prof["name"], prof["email"], prof["phone"]) if v and v in other)
    return {
        "judge_inputs_chars": len(judge),
        "name_or_email_in_judge_input": sorted(set(name_email)),
        "identity_in_judge_input": bool(name_email),
        "finding_g11_phone_in_judge_input": len(phone_in_judge),
        "finding_g10_identity_values_in_extraction_input": in_other,
        "note": "Judging must never see the name or email. G10 is a product gap reported by the audit; G11 (phone to the judge) is fixed by D72 and should read 0.",
    }


async def run_mode(args, mode: str, session_factory, settings, rubrics, inputs, manifest, prov) -> Path:
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider, build_embedding_gateway

    run_id = make_run_id(mode)
    sink: list[tuple[str, str]] = []
    llm = build_llm(settings, session_factory, args.live, args.fake, sink)
    embeddings = (
        build_embedding_gateway(settings)
        if args.live
        else EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    )
    roles = set(args.roles.split(",")) if args.roles else set(rubrics)
    ids = [
        r["id"] for r in manifest["candidates"] if r["role_code"] in roles and (args.pairs or not r["fairness_variant"])
    ]
    if args.limit:
        ids = [i for i in ids if int(i.split("-")[1][1:]) <= args.limit or i.split("-")[1].startswith("F")]
    model_label = "live" if args.live else f"fake-{args.fake}"
    out_dir = Path(args.out)
    progress = Progress(
        out_dir / f"{run_id}.progress.json",
        run_id,
        mode,
        len(ids),
        {"model": model_label, "roles": sorted(roles), "dataset_version": manifest["dataset_version"]}
        | ({"launch_id": args.launch_id} if args.launch_id else {}),
    )
    records: list[dict[str, Any]] = []
    for cid in ids:
        rec = await run_candidate(
            session_factory, llm, embeddings, rubrics[inputs[cid]["role_code"]], inputs[cid], mode, run_id
        )
        records.append(rec)
        progress.write(done=len(records), failed=sum(1 for r in records if r["status"] == "failed"), last=cid)
        print(f"{run_id} {cid}: lane={rec.get('lane')} status={rec['status']} {rec['error'] or ''}", flush=True)

    # Judging is over. Only now are the labels read.
    from evals.benchmark.ground_truth import load_outcomes
    from evals.benchmark.labels import load_labels
    from evals.benchmark.metrics import expected_for, summarize

    labels = load_labels(Path(args.dataset))
    outcomes = load_outcomes(Path(args.dataset))
    # Each record carries what its label implies, so a stored report can be
    # compared later without the dataset (the deployed dashboard, D73).
    for rec in records:
        lab, rub = labels[rec["id"]], rubrics[rec["role_code"]]
        rec["label"] = {
            "scenario": lab.scenario,
            "family": rub.family,
            "pair_of": lab.pair_of,
            "status": lab.status_for(mode),
            "expected": expected_for(lab, mode, rub),
        }
    report = {
        "harness": "hire-benchmark-lab",
        "run_id": run_id,
        "mode": mode,
        "model": model_label,
        "mechanics_only": not args.live,
        "caveat": (
            "Fake model: checks the mechanics only and says nothing about quality."
            if not args.live
            else "Live model on synthetic data with draft labels: describes this dataset only (D14)."
        ),
        "created_at": datetime.now(UTC).isoformat(),
        "dataset": {
            "version": manifest["dataset_version"],
            "generator_sha256": manifest["generator_sha256"],
            "candidates": len(ids),
            "roles": sorted(roles),
            "includes_pairs": bool(args.pairs),
        },
        "provenance": prov,
        "llm_config": {
            "version": llm.config.version,
            "assignments": {str(k): v.model_dump(mode="json") for k, v in llm.config.assignments.items()},
        },
        "label_leak_check": label_leaks(sink, labels, outcomes),
        "identity_check": identity_check(sink, inputs, ids),
        "summary": summarize(records, labels, rubrics, mode),
        "records": records,
    }
    if args.launch_id:  # started from /admin/benchmark: the server finds and stores this report (D65)
        report["launch_id"] = args.launch_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{run_id}.json"
    out.write_text(json.dumps(report, indent=2, default=str))
    progress.write(
        status="complete" if not report["summary"]["failed_candidates"]["count"] else "complete_with_failures",
        report=out.name,
    )
    print(f"report: {out}")
    return out


async def main_async(args: argparse.Namespace) -> list[Path]:
    from evals.twinlab.run import _configure_environment, check_database_url

    database_url = check_database_url(os.environ.get("RECRUITER_AI_EVAL_DATABASE_URL"))
    if args.live and not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("--live needs GEMINI_API_KEY in the environment (it is never read from .env).")
    _configure_environment(database_url, tempfile.mkdtemp(prefix="benchlab-"), args.live)
    import logging

    from evals.benchmark.inputs import load_inputs, load_manifest
    from evals.benchmark.rubric import load_rubrics
    from recruiter_ai.infra.db import create_engine, create_session_factory
    from recruiter_ai.infra.settings import get_settings

    settings = get_settings()
    assert settings.resend_api_key is None, "the email key must be off"
    logging.disable(logging.INFO)
    rubrics = load_rubrics()
    dataset = Path(args.dataset)
    inputs, manifest = load_inputs(dataset), load_manifest(dataset)
    prov = build_provenance()  # taken before the run: the code imported now is the code that runs
    engine = create_engine(settings, null_pool=True)
    session_factory = create_session_factory(engine)
    outs = []
    try:
        for mode in MODES if args.mode == "both" else (args.mode,):
            outs.append(await run_mode(args, mode, session_factory, settings, rubrics, inputs, manifest, prov))
    finally:
        await engine.dispose()
    return outs


def parser() -> argparse.ArgumentParser:
    from evals.benchmark.inputs import DATASET_DIR

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=(*MODES, "both"), default="both")
    p.add_argument("--roles", help="comma-separated role codes, e.g. BE,FE")
    p.add_argument("--limit", type=int, help="only candidates C001..C<limit> per role (smoke runs)")
    p.add_argument(
        "--pairs", action=argparse.BooleanOptionalAction, default=True, help="include protected-attribute variants"
    )
    p.add_argument("--live", action="store_true", help="use the real model provider (costs money)")
    p.add_argument("--fake", choices=("lexical", "empty"), default="lexical")
    p.add_argument("--dataset", default=str(DATASET_DIR))
    p.add_argument("--out", default=str(REPORT_DIR))
    p.add_argument("--launch-id", help="set by /admin/benchmark: ties this run's files to the page that started it")
    return p


def main() -> None:
    sys.path.insert(0, str(REPO_ROOT / "apps" / "api" / "src"))
    asyncio.run(main_async(parser().parse_args()))


if __name__ == "__main__":
    main()
