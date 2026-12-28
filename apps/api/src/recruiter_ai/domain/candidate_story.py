"""B-09: what is known about one person, per requirement, from every source.

Resume, answers, interview ratings and the interview transcript, side by side
and each attributed. By rule, from what is recorded: no model, no score, and
no view on who to hire. The verdict on a requirement only says what the sources
say together, and "mixed" when they disagree."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain import compensation
from recruiter_ai.domain.interview_feedback import RATING_LABELS, RECOMMENDATION_LABELS
from recruiter_ai.domain.enums import CandidateFunctionMatch, DecisionType
from recruiter_ai.domain.interview_plan import GOOD_RATING
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.journey import InterviewBrief, InterviewFeedback, InterviewNote
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.domain.role_editing import current_with_aliases, newest_per_criterion, resume_states
from recruiter_ai.domain.shown_evidence import supporting
from recruiter_ai.intelligence.explanation import readable
from recruiter_ai.intelligence.interview_brief import text_hash
from recruiter_ai.intelligence.judgment_contracts import CLAIMED
from recruiter_ai.intelligence.second_opinion import TWO_READINGS
from recruiter_ai.intelligence.work_history import SUM
from recruiter_ai.intelligence.eligibility import SOURCES_DISAGREE
from recruiter_ai.intelligence.interview_evidence import INTERVIEW, INTERVIEWER, counts, discussed_not_shown, rating_counts

INTERVIEW_SOURCES = (INTERVIEW, INTERVIEWER)

QUOTES = 3
SETTLED = ("supported", "absent", "contradicted")
BACKGROUND_UNCLEAR = tuple(m.value for m in CandidateFunctionMatch if m != CandidateFunctionMatch.KNOWN_MATCH)
WEIGHED = "I read this, and it doesn't settle it for me. Please decide from their words."
TWO_WAYS = "I read this line two ways, so I haven't settled it. Please decide from their words."


def _verdict(state: str | None, ratings: list[dict[str, Any]], said: list[dict[str, Any]], note: str | None = None) -> str:
    """shown | partly | claimed | against | mixed | open"""
    # D77: an interview quote says "shown" or "not met" only when it counts (says what was
    # done, or denies it in words). A vague or confident one is discussed, not shown.
    stances = {q["stance"] for q in said if counts(q["stance"], q["quote"])}
    # D75: a rating is the interviewer's view. It counts only through a note that says
    # what the candidate did; a low one can flag a disagreement, never "Not met" alone.
    values = [r["rating"] for r in ratings if r.get("counts")]
    good = state == "supported" or "shows" in stances or any(v >= GOOD_RATING for v in values)
    bad = state in ("absent", "contradicted") or "denies" in stances
    doubted = any(v < GOOD_RATING for v in values)
    if good and (bad or doubted):
        return "mixed"
    if good or bad:
        return "shown" if good else "against"
    if state == "partially_supported" and (note or "").startswith(CLAIMED):
        return "claimed"
    return "partly" if state in ("partially_supported", "adjacent") else "open"


def _list(names: list[str], most: int = 4) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _read(rows: list[dict[str, Any]]) -> str:
    """Two sentences: what is settled, what isn't. Must-haves when there are any."""
    nice = [r for r in rows if r["importance"] != "must_have"]
    disagree = [r["name"] for r in nice if r["verdict"] == "mixed"]
    unsettled = [r["name"] for r in nice if r["verdict"] in ("open", "partly", "claimed")]
    rows = [r for r in rows if r["importance"] == "must_have"] or rows
    if not rows:
        return "This role has no requirements yet."
    by = {v: [r["name"] for r in rows if r["verdict"] == v] for v in ("shown", "partly", "claimed", "against", "mixed", "open")}
    first = [f"{words} {_list(by[v])}" for v, words in (("shown", "Shown:"), ("claimed", f"{CLAIMED}:"), ("against", "Not met:")) if by[v]]
    if by["mixed"]:
        first.append(f"{'the' if first else 'The'} sources disagree on {_list(by['mixed'])}")
    still = by["partly"] + by["open"]
    one = "; ".join(first) if first else "Nothing on the list is shown yet"
    if still:
        return f"{one}. Still open: {_list(still)}."
    if by["mixed"]:
        return f"{one}. That is worth settling before you decide."
    if not disagree and not unsettled:
        return f"{one}. Nothing on the list is still open."
    return (f"{one}. Every must-have is settled."
            + (f" The sources disagree on a nice-to-have: {_list(disagree)}." if disagree else "")
            + (f" Nice-to-have still open: {_list(unsettled)}." if unsettled else ""))


async def _your_call_because(repo: TenantRepository, app: CandidateApplication) -> dict[str, Any] | None:
    """The job titles that kept the Twin from recommending someone who shows the must-haves, or None when that wasn't why."""
    decision = await repo.session.get(Decision, app.current_decision_id) if app.current_decision_id else None
    function = (decision.function_state or {}) if decision and decision.organization_id == repo.organization_id else {}
    if not function or decision.decision_type != DecisionType.RECRUITER_REVIEW.value or function.get("function_match") not in BACKGROUND_UNCLEAR:
        return None
    ids = [str(i) for i in function.get("evidence_ids") or []]
    titles = {str(e.id): e.verbatim_text.strip() for e in await repo.list_evidence_by_ids(app.id, ids) if e.verified}
    return {"job_titles": list(dict.fromkeys(titles[i] for i in ids if i in titles)),
            "another_field": function["function_match"] == CandidateFunctionMatch.KNOWN_MISMATCH.value}


async def build(repo: TenantRepository, app: CandidateApplication, goal, *, transcripts: bool = True) -> dict[str, Any]:
    db = repo.session

    def mine(model):
        return select(model).where(model.application_id == app.id, model.organization_id == repo.organization_id)

    reqs, same_as = await current_with_aliases(repo, goal)
    latest = await repo.get_latest_evaluation(app.id)
    judgments = await repo.get_judgments(app.id, evaluation_id=latest.id if latest else None)
    states = resume_states(judgments, same_as)
    # G1: where the resume and the interview disagree, the read says so; it never picks one.
    disagree = {same_as[str(j.requirement_id)]
                for j in newest_per_criterion(judgments, {UUID(old): now for old, now in same_as.items()})
                if any(isinstance(c, dict) and c.get("type") == SOURCES_DISAGREE for c in (j.contradictions or []))}
    # Two things a verdict alone doesn't say: the sum of the jobs, and a claim with nothing behind it.
    notes = {same_as[str(j.requirement_id)]: readable(j.reason)
             for j in newest_per_criterion(judgments, {UUID(old): now for old, now in same_as.items()})
             if (j.reason or "").startswith((SUM, CLAIMED))}
    disputed = {same_as[str(j.requirement_id)] for j in newest_per_criterion(judgments, {UUID(old): now for old, now in same_as.items()})
                if j.state == "unknown" and any(isinstance(u, dict) and str(u.get("text", "")).startswith(TWO_READINGS) for u in (j.unknowns or []))}
    # The lines each judgment itself points to; for something still open, only those are shown.
    cited = {same_as[str(j.requirement_id)]: set(j.evidence_ids or [])
             for j in newest_per_criterion(judgments, {UUID(old): now for old, now in same_as.items()})}
    weighed = {rid: ids for rid, ids in cited.items() if states.get(rid) == "unknown"}
    quotes: dict[str, dict[str, list[str]]] = {}
    evidence: dict[str, list[Any]] = {}
    after_interview: set[str] = set()
    for e in await repo.list_evidence(app.id):
        if e.source_type in INTERVIEW_SOURCES:
            # Shown in their own words under "said" and "ratings", never as a resume line.
            if rid := same_as.get(str(e.requirement_id)):
                after_interview.add(rid)
            continue
        if (rid := same_as.get(str(e.requirement_id))) and e.verified:
            evidence.setdefault(rid, []).append(e)
    for rid, found in evidence.items():
        # What they answered is shown, except a line that settled nothing beside a verdict something else settled
        # (an answer about Redis is no proof of PostgreSQL); a resume line only when it says what was decided.
        settled = states.get(rid) in SETTLED and rid not in disputed
        for e in [*(e for e in found if "screening" in e.source_type and not (settled and (e.state or "").lower() in ("unknown", "not_assessable"))),
                  *(e for e in (supporting(found, "contradicted") if rid in disputed else supporting(found, states.get(rid), cited.get(rid, ())) or [e for e in found if e.id in weighed.get(rid, ())]) if "screening" not in e.source_type)]:
            side = quotes.setdefault(rid, {"resume": [], "answers": []})["answers" if "screening" in e.source_type else "resume"]
            words = re.sub(r"^[-–•*]\s+", "", e.verbatim_text)
            if words not in side and len(side) < QUOTES:
                side.append(words)
    ratings: dict[str, list[dict[str, Any]]] = {}
    recommendations = []
    for f in (await db.execute(mine(InterviewFeedback).where(InterviewFeedback.status == "submitted")
                               .order_by(InterviewFeedback.submitted_at))).scalars():
        if f.recommendation:
            recommendations.append({"interviewer": f.interviewer_name, "recommendation": RECOMMENDATION_LABELS.get(f.recommendation, f.recommendation)})
        for r in f.ratings or []:
            if (rid := same_as.get(str(r.get("requirement_id")))) and r.get("rating") in RATING_LABELS:
                ratings.setdefault(rid, []).append({"interviewer": f.interviewer_name, "rating": r["rating"],
                                                    "label": RATING_LABELS[r["rating"]], "note": (r.get("note") or "").strip(),
                                                    "counts": rating_counts(r["rating"], r.get("note"))})
    said: dict[str, list[dict[str, Any]]] = {}
    for brief, body in (await db.execute(
        select(InterviewBrief, InterviewNote.body).join(InterviewNote, InterviewNote.id == InterviewBrief.note_id)
        .where(InterviewBrief.application_id == app.id, InterviewBrief.organization_id == repo.organization_id,
               InterviewBrief.status == "ready").order_by(InterviewBrief.created_at))).all() if transcripts else []:
        if brief.content.get("text_hash") != text_hash(body):
            continue  # the transcript was edited since: its quotes may no longer be there
        for row in brief.content.get("requirements", []):
            if rid := same_as.get(row["requirement_id"]):
                said.setdefault(rid, []).extend(
                    {"stance": q["stance"], "quote": q["quote"], "asked": q["asked"], "difference": row["difference"]} for q in row["said"])
    rows = []
    for r in sorted(reqs, key=lambda r: r.importance != "must_have"):
        rid = str(r.id)
        rows.append({
            "requirement_id": rid, "name": r.name, "importance": r.importance, "state": states.get(rid),
            "resume": quotes.get(rid, {}).get("resume", []), "answers": quotes.get(rid, {}).get("answers", []),
            "ratings": ratings.get(rid, []), "said": said.get(rid, []),
            "note": notes.get(rid) or ((TWO_WAYS if rid in disputed else WEIGHED if rid in weighed else None) if quotes.get(rid, {}).get("resume") else None),
            "disputed": rid in disputed,
            "verdict": "mixed" if rid in disagree else _verdict(states.get(rid), ratings.get(rid, []), said.get(rid, []), notes.get(rid)),
            # The read on this requirement was settled after the interview, not by the resume alone.
            "after_interview": rid in after_interview,
            # D77 addition 1: a must-have the interview talked about without showing it.
            # Shown beside the requirement; it changes nothing and counts against no one.
            "discussed_not_shown": (r.importance == "must_have" and rid not in after_interview and rid not in disagree
                                    and discussed_not_shown(said.get(rid, []))),
        })
    return {"read": _read(rows), "requirements": rows, "recommendations": recommendations,
            "your_call_because": await _your_call_because(repo, app),
            "open": [r["name"] for r in rows if r["verdict"] in ("open", "partly", "claimed", "mixed")]}


async def side_by_side(repo: TenantRepository, goal, ids: list[UUID]) -> list[dict[str, Any]] | None:
    """In the order asked for; None when one of them isn't in this role."""
    out = []
    for application_id in ids:
        app = await repo.get_application(application_id)
        if app is None or app.hiring_goal_id != goal.id:
            return None
        person = await repo.get_candidate(app.candidate_id)
        out.append({"application_id": str(app.id), "name": (person.name if person else None) or "Unnamed candidate",
                    "pay": compensation.view(person.pay if person else None), **await build(repo, app, goal)})
    return out
