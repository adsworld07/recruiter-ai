"""G1: read a candidate again after an interview (D68, D75-D77).

Triggered only by a person's act (D76): a transcript read the recruiter asked
for finishing (`build_interview_brief`), or interview feedback being submitted.
Never by a timer.

    verified interview quotes + interviewers' written notes   (interview_evidence)
      -> new CandidateEvidence rows (source "interview" / "interviewer")
      -> the screening re-judgment path (runtime.rejudge_with_evidence):
         judge, contracts, only what the interview spoke to, second reading
      -> the interview rules (raise / contradict / disagree / keep)
      -> eligibility, lane, a new Decision linked to the one it replaces
      -> one timeline line from the Twin

Nothing is sent, nothing is rejected, nothing moves stage: only the Twin's read
and its lane change, and a recruiter's own decision stands (stand_twin_decision).
If the interview adds nothing new and verified, nothing is written at all.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select, text

from recruiter_ai.agents.shortlisting import ShortlistingAgent
from recruiter_ai.domain.enums import (
    AttentionPriority,
    AttentionStatus,
    DecisionType,
    ProcessingJobStatus,
    RequirementImportance,
    ScreeningSessionStatus,
    TwinRunStatus,
)
from recruiter_ai.domain.erasure_guard import PersonErased, hold_person
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision
from recruiter_ai.domain.models.investigation import ScreeningSession
from recruiter_ai.domain.models.journey import InterviewBrief, InterviewFeedback, InterviewNote
from recruiter_ai.domain.models.twin_run import TimelineEvent, TwinRun
from recruiter_ai.domain.recruiter_decisions import stand_twin_decision
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.domain.shown_evidence import supporting
from recruiter_ai.intelligence import interview_evidence as ie
from recruiter_ai.intelligence.eligibility import determine_eligibility
from recruiter_ai.intelligence.explanation import explain, outcome_label
from recruiter_ai.intelligence.pronouns import neutral
from recruiter_ai.intelligence.verifier import normalize_whitespace
from recruiter_ai.llm.prompt_version import PROMPT_VERSION

logger = logging.getLogger(__name__)

# The Twin's own "a must-have is still open" notes, closed once the interview settles every must-have.
SETTLED_BY_INTERVIEW = ("must_haves_open", "screening_inconclusive")

# A resume reading that has ended in a decision. `waiting` is such a reading too:
# it ended with a screening question the Twin planned, which waits for the
# recruiter's approval (D76: only a question that went out is an answer awaited).
READ = (ProcessingJobStatus.COMPLETED.value, ProcessingJobStatus.WAITING.value)
WAITING_ON_ANSWER = "screening_response"

REJUDGE_TASK = "rejudge_from_interview"
TRIGGERS = ("interview_brief", "interview_feedback")
EVIDENCE_PREAMBLE = (
    "Verified evidence: quotes located verbatim in the candidate's own resume, screening answers or interview. "
    "An \"Interviewer's Note\" is an interviewer's written view of the candidate, not the candidate's words. "
    "Never judge tone, confidence or fluency; only what was done. "
)


def job_id(application_id: UUID, trigger: str, source_id: UUID | None) -> str:
    return f"interview-rejudge:{application_id}:{trigger}:{source_id or ''}"


async def queue_rejudgment(arq_pool: Any, application_id: UUID, trigger: str, source_id: UUID | None = None) -> None:
    """Queue a re-judgment after a person's act. A lost job is harmless: the next
    trigger reads every interview on record again."""
    if arq_pool is None:
        return
    try:
        await arq_pool.enqueue_job(REJUDGE_TASK, application_id, trigger, _job_id=job_id(application_id, trigger, source_id))
    except Exception:  # noqa: BLE001 - the feedback or brief is saved either way
        logger.exception("interview_rejudge_enqueue_failed application=%s", application_id)


def _key(source_type: str, source_id: UUID | None, requirement_id: UUID | None, quote: str) -> tuple:
    return source_type, str(source_id), str(requirement_id), normalize_whitespace(quote or "")


async def _gather(session, repo: TenantRepository, app, goal, requirements) -> tuple[list[ie.Proposal], list[dict]]:
    """Every verified interview quote and interviewer's note on record for this application."""
    from recruiter_ai.domain.role_editing import current_with_aliases
    from recruiter_ai.intelligence.interview_brief import text_hash
    from recruiter_ai.intelligence.transcript import parse

    _, same_as = await current_with_aliases(repo, goal)
    # The brief and the feedback name requirements as they are now; the judgments
    # are kept under the requirements this reading began with.
    ids: dict[str, UUID] = {}
    for r in requirements:
        ids[str(r.id)] = r.id
        ids[same_as.get(str(r.id), str(r.id))] = r.id
    proposals: list[ie.Proposal] = []
    rejected: list[dict] = []
    briefs = (await session.execute(repo.scoped(
        select(InterviewBrief).where(InterviewBrief.application_id == app.id, InterviewBrief.status == "ready")
        .order_by(InterviewBrief.created_at), InterviewBrief.organization_id))).scalars().all()
    for brief in briefs:
        note = await session.get(InterviewNote, brief.note_id)
        content = brief.content or {}
        # D37: read only with the recruiter's word on who the candidate is and on
        # consent; and only the text the brief actually read (not an edited note).
        if (note is None or not note.candidate_speaker or note.consent_confirmed_at is None
                or content.get("text_hash") != text_hash(note.body) or content.get("candidate_speaker") != note.candidate_speaker):
            continue
        p, r = ie.from_brief(content, turns=parse(note.body), speaker=note.candidate_speaker, requirement_ids=ids,
                             note_id=note.id, brief_id=brief.id)
        proposals += p
        rejected += r
    feedback = (await session.execute(repo.scoped(
        select(InterviewFeedback).where(InterviewFeedback.application_id == app.id, InterviewFeedback.status == "submitted")
        .order_by(InterviewFeedback.submitted_at), InterviewFeedback.organization_id))).scalars().all()
    for f in feedback:
        p, r = ie.from_feedback(f, requirement_ids=ids)
        proposals += p
        rejected += r
    return proposals, rejected


def _quoted(quote: str, *, end: bool = True) -> str:
    q = ie.short(quote)
    return f"“{q}”" + ("." if end and q[-1:] not in ".!?…" else "")


def _sentence(name: str, outcome: ie.Outcome) -> str:
    """One line in the Twin's voice: what changed and the words it rests on."""
    if outcome.kind == "conflict":
        first, second = outcome.quotes
        if second.source_type == ie.INTERVIEWER:
            said = f"{(second.source_locator or {}).get('interviewer') or 'the interviewer'} noted {_quoted(second.verbatim_text, end=False)}"
        else:
            said = f"in the interview they said {_quoted(second.verbatim_text, end=False)}"
        if first.source_type in (ie.INTERVIEW, ie.INTERVIEWER):
            return (f"The interview pointed both ways on {name}: {_quoted(first.verbatim_text, end=False)}, and {said}. "
                    "I haven't picked one; this is your call.")
        where = "screening answer" if first.source_type == "screening" else "resume"
        return (f"The {where} and the interview disagree on {name}. The {where} says {_quoted(first.verbatim_text, end=False)}; "
                f"{said}. I haven't picked one; this is your call.")
    q = outcome.quotes[0]
    if outcome.kind == "contradicted":
        return f"After the interview I now read {name} as not met, in their own words: {_quoted(q.verbatim_text)}"
    if q.source_type == ie.INTERVIEWER:
        who = (q.source_locator or {}).get("interviewer") or "the interviewer"
        return f"After the interview I now read {name} as shown, from {who}'s note: {_quoted(q.verbatim_text)}"
    return f"After the interview I now read {name} as shown: {_quoted(q.verbatim_text)}"


async def rejudge_from_interview(ctx: dict[str, Any], application_id: UUID, trigger: str = "interview_brief") -> dict[str, Any]:
    """Read the candidate again with what their interviews showed. Returns what happened."""
    try:
        return await _rejudge(ctx, application_id, trigger)
    except PersonErased:
        logger.info("interview_rejudge_stopped application=%s why=erased", application_id)
        return {"status": "skipped", "why": "erased"}


async def _rejudge(ctx: dict[str, Any], application_id: UUID, trigger: str) -> dict[str, Any]:
    from recruiter_ai.twin.runtime import (
        DECISION_POLICY_VERSION,
        TwinRuntime,
        _criteria_for_run,
        rejudge_with_evidence,
    )

    session_factory, llm = ctx["session_factory"], ctx["llm_gateway"]
    if trigger not in TRIGGERS:
        raise ValueError(f"unknown trigger {trigger!r}")

    # 1. Gather, verify and store what is new. One re-judgment per candidate at a time.
    async with session_factory() as session:
        app = await session.get(CandidateApplication, application_id)
        if app is None:
            return {"status": "skipped", "why": "no such application"}
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"interview-rejudge:{app.id}"})
        repo = TenantRepository(session, app.organization_id)
        cand = await session.get(Candidate, app.candidate_id)
        job = (await session.execute(repo.scoped(
            select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == app.id)
            .order_by(CandidateProcessingJob.created_at.desc()).limit(1), CandidateProcessingJob.organization_id))).scalars().first()
        resume = await repo.get_resume_artifact(app.id)
        prior_decision = await repo.get_latest_twin_decision(app.id)
        if cand is None or cand.pii_cleared_at is not None:
            return {"status": "skipped", "why": "erased"}
        if job is None or job.status not in READ or prior_decision is None:
            # Still being read: that reading ends in its own decision, and the next
            # trigger reads the interview again.
            return {"status": "skipped", "why": "the resume reading is not finished"}
        if app.waiting_for == WAITING_ON_ANSWER:
            # D76: a question went out and the candidate's answer is awaited. Its
            # reading ends in its own decision; the next trigger reads the interview.
            return {"status": "skipped", "why": "waiting on the candidate's screening answer"}
        if resume is None or not (resume.extracted_text or "").strip():
            return {"status": "skipped", "why": "no resume text to judge against"}
        goal = await repo.get_hiring_goal(app.hiring_goal_id)
        requirements = await _criteria_for_run(repo, goal, job)
        proposals, rejected = await _gather(session, repo, app, goal, requirements)
        existing = await repo.list_evidence(app.id)
        have = {_key(e.source_type, e.source_id, e.requirement_id, e.verbatim_text) for e in existing}
        new = [p for p in proposals if _key(p.source_type, p.source_id, p.requirement_id, p.verbatim_text) not in have]
        if not new:
            return {"status": "nothing_new", "rejected": rejected}
        runtime = TwinRuntime()
        run = TwinRun(
            id=uuid4(), organization_id=app.organization_id, application_id=app.id, hiring_goal_id=goal.id,
            status=TwinRunStatus.RUNNING.value, runtime_version=runtime.runtime_version, model_config_version=llm.config.version,
            prompt_version=PROMPT_VERSION,
            context_snapshot={
                **runtime.snapshot(hiring_goal_id=goal.id, application_id=app.id, intent_version=goal.intent_version,
                                   requirements_version=(await session.get(TwinRun, job.twin_run_id)).context_snapshot.get(
                                       "requirements_version") if job.twin_run_id else goal.requirements_version,
                                   policy_version=goal.policy_version, resume_artifact_id=resume.id,
                                   model_config_version=llm.config.version).model_dump(mode="json"),
                "trigger": trigger, "replaces_decision_id": str(prior_decision.id),
                "interview_evidence_version": ie.INTERVIEW_EVIDENCE_VERSION,
            },
            steps=[{"type": "interview_evidence", "version": ie.INTERVIEW_EVIDENCE_VERSION, "trigger": trigger,
                    "accepted": len(new), "rejected": rejected[:50]}],
        )
        await hold_person(session, candidate_id=app.candidate_id)
        session.add(run)
        await session.flush()
        for p in new:
            session.add(CandidateEvidence(
                id=uuid4(), organization_id=app.organization_id, application_id=app.id, requirement_id=p.requirement_id,
                evidence_type=ie.EVIDENCE_TYPE, source_type=p.source_type, source_id=p.source_id, source_locator=p.locator,
                verbatim_text=p.verbatim_text, state=p.state, verified=True,
                extraction_version=ie.INTERVIEW_EVIDENCE_VERSION, verifier_version="v2-offsets", twin_run_id=run.id))
        await session.commit()
        run_id, job_id_, prior_decision_id = run.id, job.id, prior_decision.id

    # 2. The screening re-judgment path, then the interview rules.
    async with session_factory() as session:
        app = await session.get(CandidateApplication, application_id)
        repo = TenantRepository(session, app.organization_id)
        job = await session.get(CandidateProcessingJob, job_id_)
        goal = await repo.get_hiring_goal(app.hiring_goal_id)
        requirements = await _criteria_for_run(repo, goal, job)
        run = await session.get(TwinRun, run_id)
        resume = await repo.get_resume_artifact(app.id)
        cand = await session.get(Candidate, app.candidate_id)
        prior_decision = await session.get(Decision, prior_decision_id)
        evidence_rows = list(await repo.list_evidence(app.id))
        read_against = {r.id for r in requirements}
        prior = {j.requirement_id: j for j in await repo.get_judgments(app.id) if j.requirement_id in read_against}
        spoken = [e for e in evidence_rows if e.source_type in (ie.INTERVIEW, ie.INTERVIEWER) and e.verified]
        answered = {e.requirement_id for e in spoken if e.twin_run_id == run_id}
        rejudged = await rejudge_with_evidence(
            session, llm, repo=repo, goal=goal, run=run, requirements=requirements, resume=resume,
            candidate_name=cand.name if cand else None, evidence_rows=evidence_rows, answered=answered, rejudge_open=False,
            extra_material=("Interview, the candidate's own words and interviewers' notes", "\n".join(e.verbatim_text for e in spoken)),
            extra_originals=[e.verbatim_text for e in spoken], work_date_requirements=[], evidence_preamble=EVIDENCE_PREAMBLE,
        )
        names = {r.id: r.name for r in requirements}
        changed: list[tuple[Any, ie.Outcome]] = []
        for j in rejudged.judgments:
            before = prior.get(j.requirement_id)
            outcome = ie.apply_interview_rules(
                name=names[j.requirement_id], prior_state=before.state if before else None, judged=j,
                interview_rows=[e for e in spoken if e.requirement_id == j.requirement_id],
                other_rows=[e for e in evidence_rows if e.requirement_id == j.requirement_id and e.verified
                            and e.source_type not in (ie.INTERVIEW, ie.INTERVIEWER)
                            and (before is None or e.id in (before.evidence_ids or []))],
            )
            if outcome.kind == "kept":
                continue
            j.state, j.reason = outcome.state, neutral(outcome.reason)
            j.unknowns, j.contradictions = outcome.unknowns, outcome.contradictions
            j.evidence_ids = list(dict.fromkeys([*(before.evidence_ids if before else []), *(q.id for q in outcome.quotes),
                                                 *(j.evidence_ids or [])]))
            changed.append((j, outcome))
        steps = list(run.steps)
        steps.append(rejudged.step)
        steps.append({"type": "interview_rules", "version": ie.INTERVIEW_EVIDENCE_VERSION,
                      "changes": [{"requirement_id": str(j.requirement_id), "kind": o.kind, "state": o.state} for j, o in changed]})
        if not changed:
            # Verified, but nothing it says moves the read (e.g. it confirms what the resume showed).
            await hold_person(session, candidate_id=app.candidate_id)
            run.steps = steps
            run.status = TwinRunStatus.COMPLETED.value
            await session.commit()
            return {"status": "unchanged", "rejected": [], "twin_run_id": str(run_id)}

        # 3. Eligibility, lane and a new decision: the same rules as every reading.
        effective = {**prior, **{j.requirement_id: j for j, _ in changed}}
        judgments = list(effective.values())
        eligibility = determine_eligibility(judgments, requirements, rejudged.f_match)
        completed_screening = (await session.execute(select(func.count()).select_from(ScreeningSession).where(
            ScreeningSession.application_id == app.id,
            ScreeningSession.status.in_([ScreeningSessionStatus.COMPLETE.value, ScreeningSessionStatus.ABANDONED.value])))).scalar_one() > 0
        agent = ShortlistingAgent(llm)
        _, planned_lane = agent.resolve_lane(eligibility=eligibility, decision_type=DecisionType.PROMISING.value,
                                             completed_screening=completed_screening)
        f_state = dict(prior_decision.function_state or {})
        synth = await agent.synthesize_recommendation(
            eligibility=eligibility, judgments=judgments, function_match=rejudged.f_match,
            function_state={"candidate_function": f_state.get("candidate_function"), "target_function": f_state.get("target_function")},
            requirement_names=names, outcome=outcome_label(planned_lane))
        # The last model call is behind us; from here on this writes about the person (F1).
        await hold_person(session, candidate_id=app.candidate_id)
        run.steps = steps
        session.add_all([j for j, _ in changed])
        await session.flush()
        decision_type, lane = agent.resolve_lane(eligibility=eligibility, decision_type=synth.output.decision_type,
                                                 completed_screening=completed_screening)
        state_by_req = {j.requirement_id: j.state for j in judgments}
        from_answers = set()
        for r in requirements:
            cited = supporting([e for e in evidence_rows if e.requirement_id == r.id], state_by_req.get(r.id))
            if cited and all(e.source_type == "screening" for e in cited):
                from_answers.add(r.name)
        explanation = explain(
            from_answers=from_answers, lane=lane, eligibility_reason=eligibility.reason,
            must_haves=[(r.name, state_by_req.get(r.id)) for r in requirements if r.importance == RequirementImportance.MUST_HAVE.value],
            function_state={"function_match": rejudged.f_match.value, "candidate_function": f_state.get("candidate_function"),
                            "target_function": f_state.get("target_function")},
            model_note=synth.output.reason,
        )
        all_ids = [e.id for e in evidence_rows if e.verified]
        decision = Decision(
            id=uuid4(), organization_id=app.organization_id, application_id=app.id, hiring_goal_id=app.hiring_goal_id,
            decision_type=decision_type, lane=lane, eligibility_status=eligibility.status.value, reason=explanation.text,
            evidence_ids=all_ids, requirement_states={str(k): v for k, v in state_by_req.items()},
            function_state={**f_state, "function_match": rejudged.f_match.value} if f_state else None,
            next_action=synth.output.next_action, twin_run_id=run.id,
            decision_policy_version=f"{DECISION_POLICY_VERSION}+{ie.INTERVIEW_EVIDENCE_VERSION}",
            supersedes_decision_id=prior_decision.id, created_by="twin",
        )
        session.add(decision)
        app.eligibility_status = eligibility.status.value
        stands = await stand_twin_decision(session, app, decision)

        if eligibility.status.value != "pending":
            # Every must-have is settled now. The Twin's own "must-haves open" notes
            # from the resume read are no longer true, so it closes them; anything a
            # recruiter or a question is waiting on is left as it is.
            for item in (await session.execute(select(AttentionItem).where(
                    AttentionItem.application_id == app.id,
                    AttentionItem.status == AttentionStatus.OPEN.value))).scalars():
                if (item.context or {}).get("kind") in SETTLED_BY_INTERVIEW:
                    item.status = AttentionStatus.RESOLVED.value
                    item.resolved_at = func.now()

        disagree = [(j, o) for j, o in changed if o.kind == "conflict"]
        must = {r.id for r in requirements if r.importance == RequirementImportance.MUST_HAVE.value}
        if any(j.requirement_id in must for j, _ in disagree):
            open_item = (await session.execute(select(AttentionItem.id).where(
                AttentionItem.application_id == app.id, AttentionItem.status == AttentionStatus.OPEN.value,
                AttentionItem.reason == ie.SOURCES_DISAGREE))).scalars().first()
            if open_item is None:
                which = ", ".join(names[j.requirement_id] for j, _ in disagree if j.requirement_id in must)
                session.add(AttentionItem(
                    id=uuid4(), organization_id=app.organization_id, hiring_goal_id=app.hiring_goal_id, application_id=app.id,
                    status=AttentionStatus.OPEN.value, priority=AttentionPriority.ATTENTION.value, reason=ie.SOURCES_DISAGREE,
                    context={"kind": ie.SOURCES_DISAGREE, "twin_run_id": str(run.id),
                             "title": "The resume and the interview disagree",
                             "description": (f"They disagree on {which}. I show both quotes and pick neither; "
                                             "I don't set anyone aside or contact them over it."),
                             "requirement_ids": [str(j.requirement_id) for j, _ in disagree]}))

        lines = [_sentence(names[j.requirement_id], o) for j, o in changed]
        before_lane = prior_decision.lane
        if lane != before_lane:
            lines.append(f"That moves them from “{outcome_label(before_lane)}” to “{outcome_label(lane)}”.")
        else:
            lines.append(f"They stay at “{outcome_label(lane)}”.")
        if not stands:
            lines.append("Your decision stands; this is my read beside it.")
        session.add(TimelineEvent(
            organization_id=app.organization_id, application_id=app.id, twin_run_id=run.id, title=ie.TIMELINE_TITLE,
            why=" ".join(lines), actor="twin", sort_key=400,
            event_data={"trigger": trigger, "lane_before": before_lane, "lane_after": lane,
                        "replaces_decision_id": str(prior_decision.id), "decision_id": str(decision.id),
                        "changes": [{"requirement": names[j.requirement_id], "kind": o.kind, "state": o.state,
                                     "quotes": [{"source": q.source_type, "text": q.verbatim_text} for q in o.quotes]}
                                    for j, o in changed]}))
        run.decision_id = decision.id
        run.evidence_ids = all_ids
        run.status = TwinRunStatus.COMPLETED.value
        await session.commit()
        return {"status": "rejudged", "decision_id": str(decision.id), "lane_before": before_lane, "lane_after": lane,
                "stands": stands, "changes": [o.kind for _, o in changed], "rejected": []}
