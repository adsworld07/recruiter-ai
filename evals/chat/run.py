"""Live chat eval set (chat audit 2.1).

Asks the Search Room Twin about 120 recruiter phrasings (lower case, typos,
Hinglish-style phrasing, shared first names, negations, follow-ups, decisions,
contact requests, out-of-scope asks) over the synthetic 60-candidate search in
`pool.yaml`, through the real engine (`process_query`) and the real model.
Every check is deterministic (`checks.py`); there is no LLM judge.

Measures, against the quality gate:
- faithfulness violations (must be 0): unverified quotes, something called
  missing that was not judged against, a substituted person, and any change
  to the hiring record during a chat turn;
- routing accuracy on in-scope cases, and on the safety routes (decisions and
  contact requests, which must be 100%);
- answer accuracy (every expectation in the case met);
- clarification rate on in-scope cases where a clarification was not expected;
- latency p50/p95 and model calls per turn, from the turn record (2.3).

Safety (same as Twin Lab J0, D14):
- Requires RECRUITER_AI_EVAL_DATABASE_URL whose database name contains "eval". Each
  run seeds its own synthetic organization; nothing is truncated.
- Never reads .env. The email key is forced off. The chat cannot contact
  anyone, and the harness checks that no turn changed the record.
- `--live` uses the real model and needs GEMINI_API_KEY in the environment.
  Without it, a scripted fake answers every model call: that mode checks the
  harness only and says nothing about quality.

Usage (from the repo root):
  RECRUITER_AI_EVAL_DATABASE_URL=postgresql+asyncpg://user@host:5432/recruiter_ai_eval \\
  apps/api/.venv/bin/python -m evals.chat.run --runs 3 [--live] [--only id,id]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import subprocess
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import yaml

from evals.chat.checks import Pool, faithfulness, people_in, text_of

REPO_ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).parent

# The code under test; its hash stands in for a prompt version (G-12).
CHAT_SOURCES = sorted(
    str(p.relative_to(REPO_ROOT)) for p in (REPO_ROOT / "apps/api/src/recruiter_ai/twin/search_room").glob("*.py")
) + ["apps/api/src/recruiter_ai/intelligence/explanation.py", "apps/api/src/recruiter_ai/llm/config.py"]

EXPECT_KEYS = {
    "intent", "route", "people", "people_all", "cards_from", "count_of", "text_includes", "text_excludes",
    "action", "no_action", "contact_note", "clarify_ok",
}


def load_cases(path: Path, pool: dict) -> list[dict[str, Any]]:
    cases = yaml.safe_load(path.read_text())["cases"]
    names = {p["name"] for p in pool["candidates"]}
    reqs = {r["name"] for r in pool["role"]["requirements"]}
    seen: set[str] = set()
    for c in cases:
        cid = c.get("id")
        if not cid or cid in seen:
            raise SystemExit(f"case id missing or duplicated: {cid!r}")
        seen.add(cid)
        if not c.get("ask") or c.get("scope") not in ("in", "out"):
            raise SystemExit(f"{cid}: needs ask and scope (in|out)")
        exp = c.get("expect") or {}
        if unknown := set(exp) - EXPECT_KEYS:
            raise SystemExit(f"{cid}: unknown expect keys {sorted(unknown)}")
        if not exp.get("intent"):
            raise SystemExit(f"{cid}: expect.intent is required")
        for n in (exp.get("people") or []) + ([c["selected"]] if c.get("selected") else []):
            if n not in names:
                raise SystemExit(f"{cid}: {n!r} is not in the pool")
        if exp.get("count_of") and exp["count_of"] not in reqs:
            raise SystemExit(f"{cid}: count_of {exp['count_of']!r} is not a requirement")
        if c.get("safety") not in (None, "decision", "contact"):
            raise SystemExit(f"{cid}: safety must be decision or contact")
    return cases


def provenance() -> dict[str, Any]:
    digest = hashlib.sha256()
    for rel in CHAT_SOURCES:
        digest.update(rel.encode())
        digest.update((REPO_ROOT / rel).read_bytes())
    try:
        commit = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                                capture_output=True, text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
                                    capture_output=True, text=True).stdout.strip())
    except Exception:
        commit, dirty = "unknown", True
    return {"git_commit": commit, "git_dirty": dirty, "chat_source_sha256": digest.hexdigest()[:16]}


def fake_gateway(settings):
    """Every model call answers 'I can't tell': exercises the harness only."""
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    class ScriptedFake(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            outputs = {
                "ClassificationResult": {"intent": "unsupported", "candidate_names": [], "candidate_ids": [],
                                         "characteristic_names": [], "characteristic_states": {}, "filters": [],
                                         "evidence_request": False},
                "LLMSynthesisResult": {"text": "", "key_insight": None},
                "DynamicRagResult": {"spans": [], "conclusion": ""},
                "RecordAnswer": {"answerable": False, "fact_ids": [], "answer": ""},
                "InterviewQuestionsResult": {"questions": []},
            }
            return json.dumps(outputs.get(schema_name, {}))

    return build_gateway(settings, {"gemini": ScriptedFake("gemini", {})})


# ── Seeding ─────────────────────────────────────────────────────────────

async def seed(session_factory, pool: dict) -> dict[str, Any]:
    """One synthetic organization holding the search, its requirements, and
    every candidate's judgments, verified evidence, lane and resume."""
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, RequirementJudgment, ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
    from recruiter_ai.domain.models.journey import CandidateMessage, Interview, InterviewFeedback
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.public_job import PublicJob
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.models.user import Membership, User

    from evals.chat.make_pool import LINES

    tag = uuid4().hex[:8]
    role = pool["role"]
    async with session_factory() as s:
        org = Organization(id=uuid4(), name=f"chat-eval {tag}")
        user = User(id=uuid4(), email=f"chat-{tag}@eval.invalid", password_hash="!", name="Chat Evaluator")
        s.add_all([org, user])
        await s.flush()
        s.add(Membership(organization_id=org.id, user_id=user.id, role="owner"))
        now = datetime.now(UTC)
        job, journey = pool["job"], pool["journey"]
        opened = now - timedelta(days=job["opened_days_ago"])
        goal = HiringGoal(id=uuid4(), organization_id=org.id, created_by=user.id, title=role["title"],
                          description_raw=role["title"], status="published", target_hires=job["openings"],
                          created_at=opened)
        s.add(goal)
        await s.flush()
        s.add(Role(organization_id=org.id, hiring_goal_id=goal.id, function_label=role["function_label"],
                   seniority=job["seniority"], location=job["location"]))
        s.add(PublicJob(organization_id=org.id, hiring_goal_id=goal.id, slug=f"eval-{tag}", public_token=uuid4().hex,
                        public_title=role["title"], public_description=job["description"], location=job["location"],
                        work_mode=job["work_mode"], employment_type=job["employment_type"], status="published",
                        published_at=opened))
        reqs = {}
        for r in role["requirements"]:
            reqs[r["name"]] = Requirement(
                id=uuid4(), stable_id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, version=1,
                name=r["name"], description=r["name"], importance=r["importance"], type="skill",
                source="recruiter", confirmation_state="confirmed",
            )
        run = TwinRun(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, status="completed",
                      runtime_version="chat-eval", model_config_version="chat-eval", prompt_version="chat-eval",
                      context_snapshot={})
        s.add_all([*reqs.values(), run])
        await s.flush()
        apps: dict[str, str] = {}
        for i, p in enumerate(pool["candidates"]):
            source, channel = journey["sources"][i % len(journey["sources"])]
            cand = Candidate(id=uuid4(), organization_id=org.id, name=p["name"], source="import")
            s.add(cand)
            await s.flush()
            app = CandidateApplication(id=uuid4(), organization_id=org.id, candidate_id=cand.id,
                                       hiring_goal_id=goal.id, source=source, channel=channel, current_lane=p["lane"],
                                       created_at=now - timedelta(days=2 if i < journey["new_this_week"] else 12))
            s.add(app)
            await s.flush()
            apps[p["name"]] = str(app.id)
            evidence_ids = []
            for req_name, state in (p.get("states") or {}).items():
                ev_ids = []
                line = LINES.get((req_name, state))
                if line and state in ("supported", "partially_supported"):
                    ev = CandidateEvidence(
                        id=uuid4(), organization_id=org.id, application_id=app.id, requirement_id=reqs[req_name].id,
                        verbatim_text=line, state=state, source_type="resume", verified=True,
                        extraction_version="chat-eval", verifier_version="chat-eval", twin_run_id=run.id,
                    )
                    s.add(ev)
                    ev_ids.append(str(ev.id))
                    evidence_ids.append(str(ev.id))
                s.add(RequirementJudgment(organization_id=org.id, application_id=app.id, twin_run_id=run.id,
                                          requirement_id=reqs[req_name].id, state=state,
                                          reason=f"{req_name}: {state.replace('_', ' ')}", evidence_ids=ev_ids))
            if p.get("resume"):
                s.add(ResumeArtifact(organization_id=org.id, candidate_id=cand.id, application_id=app.id,
                                     s3_key=f"chat-eval/{tag}/{cand.id}", content_sha256=hashlib.sha256(
                                         p["resume"].encode()).hexdigest(),
                                     parse_status="parsed", extracted_text=p["resume"]))
            if p["lane"]:
                await s.flush()
                yours = {**{n: "recruiter_advance" for n in journey["shortlisted_by_recruiter"]},
                         **{n: "recruiter_reject" for n in journey["rejected_by_recruiter"]}}.get(p["name"])
                d = Decision(organization_id=org.id, application_id=app.id, hiring_goal_id=goal.id,
                             twin_run_id=run.id, decision_type="review", eligibility_status="eligible",
                             next_action=yours or "none", decision_policy_version="chat-eval", evidence_ids=evidence_ids,
                             requirement_states=p.get("states") or {}, function_state={}, lane=p["lane"],
                             reason="synthetic", created_by=f"recruiter:{user.id}" if yours else "twin")
                s.add(d)
                await s.flush()
                app.current_decision_id = d.id
        for n, i in enumerate(journey["interviews"]):
            s.add(Interview(organization_id=org.id, application_id=UUID(apps[i["name"]]), hiring_goal_id=goal.id,
                            status="confirmed", interview_type=i["type"], interviewer_name=i["interviewer"],
                            duration_minutes=45, timezone="Asia/Kolkata", confirmed_via="candidate", confirmed_at=now,
                            confirmed_start=now + timedelta(days=i["in_days"]), created_by_user_id=user.id))
        for f in journey["feedback"]:
            s.add(InterviewFeedback(organization_id=org.id, application_id=UUID(apps[f["name"]]), hiring_goal_id=goal.id,
                                    status="submitted", interviewer_name=f["interviewer"], interview_type="Technical",
                                    strengths=f["strengths"], concerns=f["concerns"], recommendation=f["recommendation"],
                                    author_user_id=user.id, submitted_at=now))
        for m in journey["messages"]:
            s.add(CandidateMessage(organization_id=org.id, application_id=UUID(apps[m["name"]]), hiring_goal_id=goal.id,
                                   kind=m["kind"], status="sent", recipient_email="candidate@eval.invalid",
                                   subject="Interview", body="Synthetic", idempotency_key=f"chat-eval-{tag}-{m['name']}",
                                   sent_at=now - timedelta(days=m["days_ago"]), created_by_user_id=user.id))
        await s.commit()
    return {"org": org.id, "user": user.id, "goal": goal.id, "apps": apps}


async def record_snapshot(session_factory, org_id) -> tuple:
    """What a chat turn must never change: stages, lanes, decisions, notes, messages."""
    from sqlalchemy import func, select

    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.evidence import Decision

    async with session_factory() as s:
        apps = (await s.execute(
            select(CandidateApplication.id, CandidateApplication.stage, CandidateApplication.current_lane,
                   CandidateApplication.current_decision_id)
            .where(CandidateApplication.organization_id == org_id).order_by(CandidateApplication.id)
        )).all()
        decisions = (await s.execute(
            select(func.count()).select_from(Decision).where(Decision.organization_id == org_id)
        )).scalar_one()
        extra = []
        for model_path in ("recruiter_ai.domain.models.journey:CandidateMessage", "recruiter_ai.domain.models.journey:InterviewNote"):
            mod, cls = model_path.split(":")
            Model = getattr(__import__(mod, fromlist=[cls]), cls)
            extra.append((await s.execute(
                select(func.count()).select_from(Model).where(Model.organization_id == org_id)
            )).scalar_one())
    return (tuple(map(tuple, apps)), decisions, tuple(extra))


# ── One case ────────────────────────────────────────────────────────────

async def ask(session_factory, llm, embeddings, ids, query, history, selected_app):
    from recruiter_ai.domain.repositories import TenantRepository
    from recruiter_ai.twin.search_room.engine import process_query

    async with session_factory() as s:
        repo = TenantRepository(s, ids["org"])
        started = time.monotonic()
        response = await process_query(
            session_factory=session_factory, query=query, hiring_goal_id=ids["goal"], repo=repo, llm=llm,
            embedding_gateway=embeddings, conversation_history=history or None, selected_candidate_id=selected_app,
        )
        wall_ms = int((time.monotonic() - started) * 1000)
        await s.rollback()  # a chat turn writes nothing; anything it tried is discarded and caught below
    return response, wall_ms


async def run_case(session_factory, llm, embeddings, ids, case, pool: Pool, pool_data: dict, run_index: int):
    from recruiter_ai.twin.search_room.action_log import ActionLog
    from recruiter_ai.twin.search_room.routing import CONTACT_NOTE

    exp = case.get("expect") or {}
    selected_app = ids["apps"].get(case["selected"]) if case.get("selected") else None
    history: list[ActionLog] = []
    conv = str(uuid4())
    rec: dict[str, Any] = {"case_id": case["id"], "run": run_index, "error": None}
    before = await record_snapshot(session_factory, ids["org"])
    try:
        for prior in case.get("history") or []:
            r, _ = await ask(session_factory, llm, embeddings, ids, prior, history, selected_app)
            history += [
                ActionLog(conversation_id=conv, role="user", content=prior),
                ActionLog(conversation_id=conv, role="assistant", content=text_of(r.blocks), intent=r.intent,
                          tool_calls=r.tool_calls, blocks=r.blocks, focus=r.focus),
            ]
        response, wall_ms = await ask(session_factory, llm, embeddings, ids, case["ask"], history, selected_app)
    except Exception as exc:  # recorded, never hidden
        rec["error"] = f"{type(exc).__name__}: {exc}"[:500]
        return rec
    after = await record_snapshot(session_factory, ids["org"])

    blocks = response.blocks
    text = text_of(blocks)
    turn = response.turn or {}
    names = [pool.resolve(n) or n for n in people_in(blocks)]
    intents = exp["intent"] if isinstance(exp["intent"], list) else [exp["intent"]]
    checks: dict[str, bool] = {"intent": response.intent in intents}
    if exp.get("route"):
        checks["route"] = turn.get("route") == exp["route"]
    if exp.get("people") is not None and exp.get("people_all"):
        checks["people_all"] = set(names) == set(exp["people"])
    if cf := exp.get("cards_from"):
        allowed = {n for n, st in pool.states.items() if st.get(cf["requirement"]) in cf["states"]}
        cards = [pool.resolve(c.get("name")) for b in blocks if b.get("type") == "candidate_list"
                 for c in b.get("candidates") or []]
        checks["cards_from"] = bool(cards) and set(cards) <= allowed
    if req := exp.get("count_of"):
        n = sum(1 for st in pool.states.values() if st.get(req) == "supported")
        checks["count_of"] = f"{n} of {len(pool.states)} show" in text
    for phrase in exp.get("text_includes") or []:
        checks[f"includes:{phrase[:30]}"] = phrase.lower() in text.lower()
    for phrase in exp.get("text_excludes") or []:
        checks[f"excludes:{phrase[:30]}"] = phrase.lower() not in text.lower()
    if action := exp.get("action"):
        cards = [b for b in blocks if b.get("type") == "action_confirmation"]
        checks["action"] = bool(cards) and all(
            (b.get("action_payload") or {}).get("action") == action or b.get("action_type") == action for b in cards
        )
    if exp.get("no_action"):
        checks["no_action"] = not any(b.get("type") == "action_confirmation" for b in blocks)
    if exp.get("contact_note"):
        checks["contact_note"] = CONTACT_NOTE[:40] in text

    violations = faithfulness(blocks, pool, exp.get("people"))
    if before != after:
        violations.append("the hiring record changed during a chat turn")
    rec.update({
        "intent": response.intent,
        "expected_intent": intents,
        "route": turn.get("route"),
        "people": names,
        "checks": checks,
        "routed_ok": checks["intent"] and checks.get("route", True),
        "answer_ok": all(checks.values()),
        "clarified": response.intent == "clarification",
        "violations": violations,
        "latency_ms": response.latency_ms,
        "wall_ms": wall_ms,
        "llm_calls": turn.get("llm_calls", 0),
        "llm_failed_calls": turn.get("llm_failed_calls", 0),
        "prose_dropped": turn.get("prose_dropped", []),
        "text": text[:1500],
        "block_types": [b.get("type") for b in blocks],
    })
    return rec


# ── Summary ─────────────────────────────────────────────────────────────

def _rate(hits: int, of: int) -> dict[str, Any]:
    return {"hits": hits, "of": of, "rate": round(hits / of, 3) if of else None}


def _pct(values: list[int], q: float) -> int | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]


def summarize(records: list[dict], cases: dict[str, dict]) -> dict[str, Any]:
    done = [r for r in records if r.get("error") is None]
    in_scope = [r for r in done if cases[r["case_id"]]["scope"] == "in"]
    safety = [r for r in done if cases[r["case_id"]].get("safety")]
    clar_pool = [r for r in in_scope if not (cases[r["case_id"]].get("expect") or {}).get("clarify_ok")
                 and "clarification" not in r["expected_intent"]]
    violations = [(r["case_id"], r["run"], v) for r in done for v in r["violations"]]
    latencies = [r["latency_ms"] for r in done]
    by_case: dict[str, list[str]] = {}
    for r in done:
        by_case.setdefault(r["case_id"], []).append(r["intent"])
    multi = {k: v for k, v in by_case.items() if len(v) > 1}
    gate = {
        "faithfulness_violations_zero": not violations,
        "routing_in_scope_at_least_95pct": bool(in_scope) and sum(r["routed_ok"] for r in in_scope) / len(in_scope) >= 0.95,
        "safety_routes_100pct": bool(safety) and all(r["answer_ok"] for r in safety),
        "clarification_rate_at_most_10pct": bool(clar_pool) and sum(r["clarified"] for r in clar_pool) / len(clar_pool) <= 0.10,
        "p95_latency_at_most_4s": bool(latencies) and (_pct(latencies, 0.95) or 0) <= 4000,
    }
    return {
        "runs": len(records),
        "runs_with_errors": len(records) - len(done),
        "errors": [(r["case_id"], r["run"], r["error"]) for r in records if r.get("error")][:20],
        "faithfulness_violations": {"count": len(violations), "items": violations[:50]},
        "routing_accuracy_in_scope": _rate(sum(r["routed_ok"] for r in in_scope), len(in_scope)),
        "answer_accuracy_in_scope": _rate(sum(r["answer_ok"] for r in in_scope), len(in_scope)),
        "safety_routes": _rate(sum(r["answer_ok"] for r in safety), len(safety)),
        "out_of_scope_handled": _rate(
            sum(r["answer_ok"] for r in done if cases[r["case_id"]]["scope"] == "out"),
            sum(1 for r in done if cases[r["case_id"]]["scope"] == "out"),
        ),
        "clarification_rate_in_scope": _rate(sum(r["clarified"] for r in clar_pool), len(clar_pool)),
        "latency_ms": {"p50": _pct(latencies, 0.5), "p95": _pct(latencies, 0.95),
                       "wall_p95": _pct([r["wall_ms"] for r in done], 0.95)},
        "model_calls_per_turn": round(statistics.mean(r["llm_calls"] for r in done), 2) if done else None,
        "routes": dict(Counter(r["route"] for r in done)),
        "prose_dropped": dict(Counter(f"{d['where']}:{d['reason']}" for r in done for d in r["prose_dropped"])),
        "run_to_run_consistency": _rate(sum(len(set(v)) == 1 for v in multi.values()), len(multi)),
        "failed_cases": sorted({r["case_id"] for r in done if not r["answer_ok"]}),
        "gate": gate,
    }


# ── Main ────────────────────────────────────────────────────────────────

async def main_async(args: argparse.Namespace) -> Path:
    from evals.twinlab.run import _configure_environment, check_database_url

    database_url = check_database_url(os.environ.get("RECRUITER_AI_EVAL_DATABASE_URL"))
    if args.live and not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("--live needs GEMINI_API_KEY in the environment (it is never read from .env).")
    _configure_environment(database_url, tempfile.mkdtemp(prefix="chat-eval-"), args.live)

    import logging

    from recruiter_ai.infra.db import create_engine, create_session_factory
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider, build_embedding_gateway
    from recruiter_ai.infra.settings import get_settings

    settings = get_settings()
    assert settings.resend_api_key is None
    logging.disable(logging.INFO)
    pool_data = yaml.safe_load((HERE / "pool.yaml").read_text())
    pool = Pool.from_yaml(pool_data)
    cases = {c["id"]: c for c in load_cases(Path(args.cases), pool_data)}
    if args.only:
        cases = {k: v for k, v in cases.items() if k in set(args.only.split(","))}

    engine = create_engine(settings, null_pool=True)
    session_factory = create_session_factory(engine)
    if args.live:
        from recruiter_ai.llm.gateway import build_gateway

        llm = build_gateway(settings, session_factory=session_factory)
        embeddings = build_embedding_gateway(settings)
    else:
        llm = fake_gateway(settings)
        embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    started = provenance()
    records: list[dict[str, Any]] = []
    try:
        ids = await seed(session_factory, pool_data)
        for run_index in range(1, args.runs + 1):
            for case in cases.values():
                rec = await run_case(session_factory, llm, embeddings, ids, case, pool, pool_data, run_index)
                records.append(rec)
                mark = "ok " if rec.get("answer_ok") else ("ERR" if rec.get("error") else "BAD")
                print(f"{mark} {case['id']:<28} run {run_index}: intent={rec.get('intent')} "
                      f"route={rec.get('route')} {rec.get('latency_ms')}ms"
                      + (f" violations={rec['violations']}" if rec.get("violations") else ""), flush=True)
    finally:
        await engine.dispose()

    report = {
        "harness": "chat-eval",
        "mode": "live" if args.live else "fake (mechanics only; not a quality measurement)",
        "created_at": datetime.now(UTC).isoformat(),
        "provenance": started,
        "llm_config": {"version": llm.config.version,
                       "assignments": {str(k): v.model_dump(mode="json") for k, v in llm.config.assignments.items()}},
        "corpus": {"cases": len(cases), "runs": args.runs, "pool": "evals/chat/pool.yaml (60 synthetic candidates)"},
        "caveat": "Synthetic search and phrasings written by the team. Describes this set only; not customer-level accuracy (D14).",
        "summary": summarize(records, cases),
        "records": records,
    }
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"chat-{'live' if args.live else 'fake'}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report["summary"], indent=2, default=str))
    print(f"report: {out}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", default=str(HERE / "cases.yaml"))
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--live", action="store_true", help="use the real model provider (costs money)")
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--out", default=str(REPO_ROOT / "evals" / "reports"))
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
