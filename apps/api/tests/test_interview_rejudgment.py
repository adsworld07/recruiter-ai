"""G1: interview evidence can change the Twin's read, eligibility and lane (D68, D75-D77).

Every case reads a real candidate through the real pipeline (scripted model),
asks for a transcript read the way a recruiter does (named speaker, consent),
and lets the real brief job finish, which is what triggers the re-judgment.

The rules pinned here:
- an answer that says what was done can raise an unknown must-have;
- a vague answer, or a confident one with no content, changes nothing;
- only the candidate's own verbatim denial can make a requirement contradicted;
- a resume-versus-interview disagreement goes to the recruiter with both quotes;
- an unverified quote, or a rating with no written note, changes nothing;
- nothing is sent, moved or rejected; every re-judgment is a new record linked
  to the one it replaces;
- the judge never sees the candidate's name, email or phone number.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from tests.conftest import register_user
from tests.interview_rejudge_support import RESUME, ScriptedModel, gateway, read_candidate, snapshot
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import InterviewBrief, InterviewFeedback, InterviewNote
from recruiter_ai.domain.models.twin_run import TimelineEvent, TwinRun
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.intelligence import interview_evidence as ie
from recruiter_ai.intelligence.interview_brief import build_interview_brief

SHOWN = RESUME.replace(
    "- Mentored 3 engineers", "- Moved our Kubernetes workloads to 12 newer machines over one weekend.\n- Mentored 3 engineers")
DENIED = RESUME.replace(
    "- Mentored 3 engineers", "- I have not used Kubernetes; our platform team ran it.\n- Mentored 3 engineers")

STRONG = "I moved our Kubernetes workloads to 12 newer machines and cut a deploy from an hour to ten minutes."
VAGUE = "I think I've played with Kubernetes a bit, mostly reading about it."
CONFIDENT = "Kubernetes is honestly my strongest skill and I'm extremely confident I'm one of the best at it."
DENIES = "I haven't used Kubernetes myself; our platform team ran all of it."


def talk(answer: str) -> str:
    return (f"Dev Rao: Tell me about Kubernetes in your last role.\nAsha Testcase: {answer}\n"
            "Dev Rao: Thank you, that's all from me.\n")


async def requirement_number(session_factory, ids, name: str) -> int:
    """The number the brief gives a requirement (the same list the brief job reads)."""
    from recruiter_ai.domain.role_editing import current_with_aliases

    async with session_factory() as s:
        repo = TenantRepository(s, ids["org"])
        reqs, _ = await current_with_aliases(repo, await s.get(HiringGoal, ids["goal"]))
        return next(n for n, r in enumerate(reqs, 1) if r.name == name)


async def interview(session_factory, ids, model: ScriptedModel, answer: str, *, stance: str = "shows",
                    quote: str | None = None, transcript: str | None = None, keep: bool = False) -> UUID:
    """Upload a transcript, name the candidate's speaker, confirm consent, and run the brief job.
    With ``keep`` the model's brief is the one already set on it."""
    number = await requirement_number(session_factory, ids, "Kubernetes")
    if not keep:
        model.brief = [{"requirement": number, "stance": stance, "quote": quote or answer, "turn": 1}]
    now = datetime.now(UTC)
    async with session_factory() as s:
        note = InterviewNote(id=uuid4(), organization_id=ids["org"], application_id=ids["app"], kind="transcript",
                             source="uploaded", title="Technical interview", body=transcript or talk(answer),
                             file_name="interview.txt", created_by_user_id=ids["user"], consent_confirmed_by=ids["user"],
                             consent_confirmed_at=now, candidate_speaker="Asha Testcase")
        s.add(note)
        await s.flush()
        brief = InterviewBrief(id=uuid4(), organization_id=ids["org"], application_id=ids["app"], hiring_goal_id=ids["goal"],
                               note_id=note.id, status="queued", requested_by_user_id=ids["user"], content={})
        s.add(brief)
        await s.commit()
        brief_id = brief.id
    await build_interview_brief({"session_factory": session_factory, "llm_gateway": gateway_of(model)}, brief_id)
    async with session_factory() as s:
        assert (await s.get(InterviewBrief, brief_id)).status == "ready"
    return brief_id


_GATEWAYS: dict[int, Any] = {}


def gateway_of(model: ScriptedModel):
    return _GATEWAYS[id(model)]


async def candidate(session_factory, settings, resume: str = RESUME, *, question: str | None = None,
                    **kw) -> tuple[dict, ScriptedModel]:
    model = ScriptedModel()
    model.question = question  # a screening question planned for an open must-have, waiting on the recruiter
    _GATEWAYS[id(model)] = gateway(settings, model)
    ids = await read_candidate(session_factory, _GATEWAYS[id(model)], resume=resume, **kw)
    return ids, model


async def state_of(session_factory, ids, key: str) -> str:
    async with session_factory() as s:
        judgments = await TenantRepository(s, ids["org"]).get_judgments(ids["app"])
        return next(j.state for j in judgments if j.requirement_id == ids["reqs"][key])


async def decisions(session_factory, ids) -> list[Decision]:
    async with session_factory() as s:
        return list((await s.execute(select(Decision).where(Decision.application_id == ids["app"])
                                     .order_by(Decision.created_at))).scalars())


async def twin_lines(session_factory, ids) -> list[str]:
    async with session_factory() as s:
        rows = (await s.execute(select(TimelineEvent).where(TimelineEvent.application_id == ids["app"],
                                                            TimelineEvent.title == ie.TIMELINE_TITLE)
                                .order_by(TimelineEvent.created_at))).scalars().all()
        assert all(r.actor == "twin" for r in rows)
        return [r.why for r in rows]


async def open_kinds(session_factory, ids) -> list[str]:
    async with session_factory() as s:
        rows = (await s.execute(select(AttentionItem).where(AttentionItem.application_id == ids["app"],
                                                            AttentionItem.status == "open"))).scalars().all()
        return sorted((r.context or {}).get("kind") for r in rows)


async def outward(session_factory, ids) -> dict[str, int]:
    """Anything that could have reached a person, or moved them."""
    from sqlalchemy import text

    sql = {
        "messages": "SELECT count(*) FROM candidate_messages WHERE organization_id=:o",
        "screening": "SELECT count(*) FROM investigation_communications c JOIN investigations i ON i.id=c.investigation_id "
                     "WHERE i.organization_id=:o",
        "interviews": "SELECT count(*) FROM interviews WHERE organization_id=:o",
        "outbox": "SELECT count(*) FROM outbox_events WHERE organization_id=:o AND (event_type ILIKE '%email%' OR "
                  "event_type ILIKE '%message%' OR event_type ILIKE '%send%' OR event_type ILIKE '%invit%')",
    }
    async with session_factory() as s:
        out = {k: int((await s.execute(text(q), {"o": ids["org"]})).scalar_one()) for k, q in sql.items()}
        app = await s.get(CandidateApplication, ids["app"])
        out["stage"] = app.stage
        return out


# ─────────────────────────────────────────────────────────────── the rules, pure


@pytest.mark.parametrize("quote", [
    STRONG,
    "We migrated the ledger to PostgreSQL 16 and I wrote the cut-over runbook.",
    "I led the on-call rotation for payouts and brought pages down from 30 a week to 4.",
])
def test_an_answer_that_says_what_was_done_has_content(quote: str) -> None:
    assert ie.has_content(quote)


@pytest.mark.parametrize("quote", [
    VAGUE,
    CONFIDENT,
    "I know Kubernetes inside out.",
    "I'm a fast learner and I'd pick it up quickly.",
    "Yes, definitely, lots of Kubernetes.",
    "I would probably use Helm for that.",
    "Kubernetes, yes.",
])
def test_vague_confident_or_hypothetical_answers_have_no_content(quote: str) -> None:
    assert not ie.has_content(quote)


def test_an_interviewers_note_counts_only_when_it_says_what_the_candidate_did() -> None:
    assert ie.has_content("Walked me through how they moved Kubernetes workloads to 12 newer machines.", speaker="interviewer")
    for note in ("Strong.", "Great candidate, very confident.", "Knows Kubernetes well.", ""):
        assert not ie.has_content(note, speaker="interviewer")


def test_sources_disagreeing_on_a_must_have_goes_to_the_recruiter_never_to_not_a_match() -> None:
    from types import SimpleNamespace as NS

    from recruiter_ai.agents.shortlisting import ShortlistingAgent
    from recruiter_ai.domain.enums import CandidateFunctionMatch, DecisionType
    from recruiter_ai.intelligence.eligibility import determine_eligibility

    rid = uuid4()
    req = NS(id=rid, name="Kubernetes", importance="must_have", type="skill")
    disagree = NS(requirement_id=rid, state="unknown",
                  contradictions=[{"type": ie.SOURCES_DISAGREE, "source": "resume", "text": "a"},
                                  {"type": ie.SOURCES_DISAGREE, "source": "interview", "text": "b"}])
    result = determine_eligibility([disagree], [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert result.sources_disagree
    assert ShortlistingAgent(None).resolve_lane(result, "promising") == (DecisionType.RECRUITER_REVIEW.value, "4")
    # The flag never appears without that contradiction type: resume-only reads are untouched.
    plain = NS(requirement_id=rid, state="unknown", contradictions=[])
    assert not determine_eligibility([plain], [req], CandidateFunctionMatch.KNOWN_MATCH).sources_disagree


# ─────────────────────────────────────────────────────────── through the product


@pytest.mark.asyncio
async def test_a_strong_interview_raises_an_unknown_must_have(session_factory, settings) -> None:
    ids, model = await candidate(session_factory, settings)
    [before] = await decisions(session_factory, ids)
    assert before.lane == "2" and await state_of(session_factory, ids, "kubernetes") == "unknown"
    assert await open_kinds(session_factory, ids) == ["must_haves_open"]

    await interview(session_factory, ids, model, STRONG)

    assert await state_of(session_factory, ids, "kubernetes") == "supported"
    # The resume read's "a must-have is still open" note is no longer true, so it is closed.
    assert await open_kinds(session_factory, ids) == []
    old, new = await decisions(session_factory, ids)
    assert old.id == before.id and old.lane == "2"  # the earlier record is untouched
    assert new.lane == "1" and new.supersedes_decision_id == old.id and new.created_by == "twin"
    async with session_factory() as s:
        app = await s.get(CandidateApplication, ids["app"])
        assert app.current_decision_id == new.id and app.current_lane == "1"
        run = await s.get(TwinRun, new.twin_run_id)
        assert run.id != old.twin_run_id and run.context_snapshot["trigger"] == "interview_brief"
        [ev] = (await s.execute(select(CandidateEvidence).where(CandidateEvidence.application_id == ids["app"],
                                                               CandidateEvidence.source_type == ie.INTERVIEW))).scalars().all()
        assert ev.verified and ev.verbatim_text == STRONG and ev.requirement_id == ids["reqs"]["kubernetes"]
        assert ev.id in new.evidence_ids
    [line] = await twin_lines(session_factory, ids)
    assert line == (f"After the interview I now read Kubernetes as shown: “{STRONG}” "
                    "That moves them from “Needs a question answered before a decision” to “Recommended for the shortlist”.")
    assert (await outward(session_factory, ids)) == {"messages": 0, "screening": 0, "interviews": 0, "outbox": 0, "stage": "applied"}


@pytest.mark.asyncio
async def test_a_weak_vague_interview_changes_nothing(session_factory, settings) -> None:
    ids, model = await candidate(session_factory, settings)
    before = await snapshot(session_factory, ids)
    await interview(session_factory, ids, model, VAGUE)
    assert await snapshot(session_factory, ids) == before
    assert await twin_lines(session_factory, ids) == []
    assert await open_kinds(session_factory, ids) == ["must_haves_open"]  # still open: nothing was settled


@pytest.mark.asyncio
async def test_a_confident_answer_with_no_content_changes_nothing(session_factory, settings) -> None:
    ids, model = await candidate(session_factory, settings)
    before = await snapshot(session_factory, ids)
    await interview(session_factory, ids, model, CONFIDENT)
    assert await snapshot(session_factory, ids) == before


@pytest.mark.asyncio
async def test_the_candidates_own_verbatim_denial_contradicts_the_requirement(session_factory, settings) -> None:
    ids, model = await candidate(session_factory, settings)
    await interview(session_factory, ids, model, DENIES, stance="denies")
    assert await state_of(session_factory, ids, "kubernetes") == "contradicted"
    _, new = await decisions(session_factory, ids)
    assert new.lane == "3" and new.eligibility_status == "ineligible"
    [line] = await twin_lines(session_factory, ids)
    assert line.startswith(f"After the interview I now read Kubernetes as not met, in their own words: “{DENIES}”")
    assert "“Not a match on the evidence”" in line
    # The Twin's read moved; the candidate did not. Nobody was told anything.
    assert (await outward(session_factory, ids)) == {"messages": 0, "screening": 0, "interviews": 0, "outbox": 0, "stage": "applied"}


@pytest.mark.asyncio
async def test_resume_versus_interview_conflict_goes_to_needs_you_with_both_quotes(client, app, session_factory, settings) -> None:
    user = await register_user(client, email="rina@g1conflict.example.com", organization_name="G1 Conflict")
    ids, model = await candidate(session_factory, settings, SHOWN, org_id=UUID(user["organization_id"]), user_id=UUID(user["user_id"]))
    [before] = await decisions(session_factory, ids)
    assert before.lane == "1"

    await interview(session_factory, ids, model, DENIES, stance="denies")

    _, new = await decisions(session_factory, ids)
    assert new.lane == "4" and new.decision_type == "recruiter_review"  # never "not a match"
    async with session_factory() as s:
        judgments = await TenantRepository(s, ids["org"]).get_judgments(ids["app"])
        k8s = next(j for j in judgments if j.requirement_id == ids["reqs"]["kubernetes"])
        assert k8s.state == "unknown"
        assert {(c["source"], c["text"]) for c in k8s.contradictions} == {
            ("resume", "Moved our Kubernetes workloads to 12 newer machines over one weekend."), ("interview", DENIES)}
        [item] = (await s.execute(select(AttentionItem).where(AttentionItem.application_id == ids["app"],
                                                              AttentionItem.status == "open"))).scalars().all()
        assert item.reason == ie.SOURCES_DISAGREE and item.context["kind"] == ie.SOURCES_DISAGREE
    [line] = await twin_lines(session_factory, ids)
    assert line.startswith("The resume and the interview disagree on Kubernetes. The resume says “Moved our Kubernetes workloads")
    assert f"in the interview they said “{DENIES}”" in line and "your call" in line

    # What the recruiter sees: both quotes, each with where it came from, and a "Needs you" step.
    judged = (await client.get(f"/v1/applications/{ids['app']}/judgment")).json()
    row = next(c for c in judged["core"] if c["name"] == "Kubernetes")
    assert row["assessment"] == "Sources disagree"
    assert [(e["source"], e["text"]) for e in row["evidence"]] == [
        ("From the resume", "Moved our Kubernetes workloads to 12 newer machines over one weekend."),
        ("From the interview", DENIES)]
    python = next(c for c in judged["core"] if c["name"] == "Python backend services")
    assert {e["source"] for e in python["evidence"]} == {"From the resume"}
    # The per-requirement story agrees: sources disagree, and the interview's words are never a resume line.
    story = (await client.get(f"/v1/applications/{ids['app']}/story")).json()
    k8s_row = next(r for r in story["requirements"] if r["name"] == "Kubernetes")
    assert k8s_row["verdict"] == "mixed" and k8s_row["after_interview"] is True
    assert DENIES not in k8s_row["resume"] and any(q["quote"] == DENIES for q in k8s_row["said"])
    step = (await client.get(f"/v1/applications/{ids['app']}")).json()["next_step"]
    assert step["who"] == "you" and step["kind"] == ie.SOURCES_DISAGREE
    assert (await outward(session_factory, ids))["stage"] == "applied"


@pytest.mark.asyncio
async def test_an_interview_that_shows_what_the_resume_denied_is_also_a_conflict(session_factory, settings) -> None:
    ids, model = await candidate(session_factory, settings, DENIED)
    [before] = await decisions(session_factory, ids)
    assert before.lane == "3"
    await interview(session_factory, ids, model, STRONG)
    _, new = await decisions(session_factory, ids)
    assert new.lane == "4" and await state_of(session_factory, ids, "kubernetes") == "unknown"


@pytest.mark.asyncio
async def test_an_unverified_interview_quote_is_ignored(session_factory, settings) -> None:
    ids, model = await candidate(session_factory, settings)
    before = await snapshot(session_factory, ids)
    brief_id = await interview(session_factory, ids, model, VAGUE)
    # A quote nobody said, planted in a stored brief (as a bug or a tampered row would):
    # the re-judgment verifies it again against the candidate's own turns and drops it.
    from recruiter_ai.twin.interview_rejudge import rejudge_from_interview

    async with session_factory() as s:
        brief = await s.get(InterviewBrief, brief_id)
        content = dict(brief.content)
        rows = [dict(r) for r in content["requirements"]]
        for r in rows:
            if r["name"] == "Kubernetes":
                r["said"] = [{"stance": "shows", "quote": STRONG, "turn": 1, "asked": None}]
        content["requirements"] = rows
        brief.content = content
        await s.commit()
    result = await rejudge_from_interview({"session_factory": session_factory, "llm_gateway": gateway_of(model)},
                                          ids["app"], trigger="interview_brief")
    assert result["status"] == "nothing_new" and result["rejected"][0]["why"] == "not found in the candidate's own words"
    assert await snapshot(session_factory, ids) == before


@pytest.mark.asyncio
async def test_an_interviewer_rating_with_no_note_changes_nothing(client, app, session_factory, settings) -> None:
    from recruiter_ai.twin.interview_rejudge import REJUDGE_TASK, rejudge_from_interview

    user = await register_user(client, email="rina@g1rating.example.com", organization_name="G1 Rating")
    ids, model = await candidate(session_factory, settings, org_id=UUID(user["organization_id"]), user_id=UUID(user["user_id"]))
    before = await snapshot(session_factory, ids)
    k8s = str(ids["reqs"]["kubernetes"])
    res = await client.post(f"/v1/applications/{ids['app']}/feedback", json={
        "interview_type": "Technical", "recommendation": "strongly_recommend", "submit": True,
        "ratings": [{"requirement_id": k8s, "name": "Kubernetes", "rating": 4}]})
    assert res.status_code == 201, res.text
    # Submitting feedback is a trigger (D76): the re-judgment is queued, never run on a timer.
    pool = app.state.arq_pool
    assert any(c.args[:2] == (REJUDGE_TASK, ids["app"]) for c in pool.enqueue_job.await_args_list)
    result = await rejudge_from_interview({"session_factory": session_factory, "llm_gateway": gateway_of(model)},
                                          ids["app"], trigger="interview_feedback")
    assert result["status"] == "nothing_new"
    after = await snapshot(session_factory, ids)
    assert after["decisions"] == before["decisions"] and after["judgments"] == before["judgments"]


@pytest.mark.asyncio
async def test_an_interviewers_note_that_says_what_was_done_counts_as_their_view(session_factory, settings) -> None:
    from recruiter_ai.twin.interview_rejudge import rejudge_from_interview

    ids, model = await candidate(session_factory, settings)
    note = "Walked me through how they moved Kubernetes workloads to 12 newer machines."
    async with session_factory() as s:
        s.add(InterviewFeedback(id=uuid4(), organization_id=ids["org"], application_id=ids["app"], hiring_goal_id=ids["goal"],
                                status="submitted", interviewer_name="Dev Rao", interview_type="Technical",
                                ratings=[{"requirement_id": str(ids["reqs"]["kubernetes"]), "name": "Kubernetes", "rating": 4,
                                          "note": note}],
                                recommendation="recommend", author_user_id=ids["user"], submitted_at=datetime.now(UTC)))
        await s.commit()
    result = await rejudge_from_interview({"session_factory": session_factory, "llm_gateway": gateway_of(model)},
                                          ids["app"], trigger="interview_feedback")
    assert result["status"] == "rejudged"
    assert await state_of(session_factory, ids, "kubernetes") == "supported"
    async with session_factory() as s:
        [ev] = (await s.execute(select(CandidateEvidence).where(CandidateEvidence.application_id == ids["app"],
                                                               CandidateEvidence.source_type == ie.INTERVIEWER))).scalars().all()
        assert ev.verbatim_text == note and ev.verified
    [line] = await twin_lines(session_factory, ids)
    assert line.startswith(f"After the interview I now read Kubernetes as shown, from Dev Rao's note: “{note}”")
    # The same trigger again finds nothing new: no second record.
    again = await rejudge_from_interview({"session_factory": session_factory, "llm_gateway": gateway_of(model)},
                                         ids["app"], trigger="interview_feedback")
    assert again["status"] == "nothing_new" and len(await decisions(session_factory, ids)) == 2


@pytest.mark.asyncio
async def test_a_negative_interviewer_note_cannot_contradict_a_requirement(session_factory, settings) -> None:
    from recruiter_ai.twin.interview_rejudge import rejudge_from_interview

    ids, model = await candidate(session_factory, settings)
    before = await snapshot(session_factory, ids)
    async with session_factory() as s:
        s.add(InterviewFeedback(id=uuid4(), organization_id=ids["org"], application_id=ids["app"], hiring_goal_id=ids["goal"],
                                status="submitted", interviewer_name="Dev Rao", interview_type="Technical",
                                ratings=[{"requirement_id": str(ids["reqs"]["kubernetes"]), "name": "Kubernetes", "rating": 1,
                                          "note": "Said they have never used Kubernetes."}],
                                recommendation="do_not_recommend", author_user_id=ids["user"], submitted_at=datetime.now(UTC)))
        await s.commit()
    await rejudge_from_interview({"session_factory": session_factory, "llm_gateway": gateway_of(model)},
                                 ids["app"], trigger="interview_feedback")
    after = await snapshot(session_factory, ids)
    assert after["decisions"] == before["decisions"] and after["judgments"] == before["judgments"]


@pytest.mark.asyncio
async def test_transcript_text_is_masked_before_judging(session_factory, settings) -> None:
    ids, model = await candidate(session_factory, settings)
    said = ("Asha Testcase here, reach me at asha.testcase@example.com or +91 98765 43210. "
            "I moved our Kubernetes workloads to 12 newer machines in two weekends.")
    await interview(session_factory, ids, model, said, quote=said)
    assert await state_of(session_factory, ids, "kubernetes") == "supported"
    judged = [t for schema, t in model.inputs if schema in ("JudgeResult", "BriefResult")]
    rejudge = [t for schema, t in model.inputs if schema == "JudgeResult"][-1]
    assert "Interview Evidence (Requirement" in rejudge and "[email]" in rejudge and "[phone]" in rejudge
    for text in judged:
        assert "asha.testcase@example.com" not in text and "98765 43210" not in text and "Asha Testcase" not in text


@pytest.mark.asyncio
async def test_a_recruiters_decision_stands_and_the_new_read_is_kept_beside_it(client, app, session_factory, settings) -> None:
    user = await register_user(client, email="rina@g1stands.example.com", organization_name="G1 Stands")
    ids, model = await candidate(session_factory, settings, org_id=UUID(user["organization_id"]), user_id=UUID(user["user_id"]))
    res = await client.post(f"/v1/applications/{ids['app']}/decisions", json={"action": "advance", "reason": "Strong backend."})
    assert res.status_code == 201, res.text
    async with session_factory() as s:
        recruiter = (await s.get(CandidateApplication, ids["app"])).current_decision_id
        stage = (await s.get(CandidateApplication, ids["app"])).stage
    await interview(session_factory, ids, model, STRONG)
    async with session_factory() as s:
        app_row = await s.get(CandidateApplication, ids["app"])
        assert app_row.current_decision_id == recruiter and app_row.stage == stage
        twin = (await s.execute(select(func.count()).select_from(Decision).where(Decision.application_id == ids["app"],
                                                                                  Decision.created_by == "twin"))).scalar_one()
        assert twin == 2


# ─────────────────────────────────────── D77 addition 1: discussed, not shown


def test_discussed_not_shown_needs_a_quote_and_none_that_counts() -> None:
    assert ie.discussed_not_shown([{"stance": "shows", "quote": VAGUE}]) is True
    assert ie.discussed_not_shown([{"stance": "shows", "quote": CONFIDENT}]) is True
    assert ie.discussed_not_shown([{"stance": "mentioned", "quote": "Kubernetes came up at my last job."}]) is True
    assert ie.discussed_not_shown([]) is False  # nobody can tell it was discussed: say nothing
    assert ie.discussed_not_shown([{"stance": "shows", "quote": STRONG}]) is False
    assert ie.discussed_not_shown([{"stance": "denies", "quote": DENIES}]) is False


async def story_row(client, ids, name: str) -> dict:
    story = (await client.get(f"/v1/applications/{ids['app']}/story")).json()
    return next(r for r in story["requirements"] if r["name"] == name)


@pytest.mark.asyncio
async def test_a_vague_answer_on_a_must_have_shows_discussed_not_shown(client, app, session_factory, settings) -> None:
    user = await register_user(client, email="rina@g1vague.example.com", organization_name="G1 Vague")
    ids, model = await candidate(session_factory, settings, org_id=UUID(user["organization_id"]), user_id=UUID(user["user_id"]))
    before = await snapshot(session_factory, ids)
    [decision] = await decisions(session_factory, ids)

    await interview(session_factory, ids, model, VAGUE)

    # Nothing about the read moves: same state, same eligibility, same lane, no new decision.
    assert await snapshot(session_factory, ids) == before
    assert [d.id for d in await decisions(session_factory, ids)] == [decision.id]
    k8s = await story_row(client, ids, "Kubernetes")
    assert k8s["discussed_not_shown"] is True
    # Not shown and never counted against them: the vague quote moves neither the state nor the verdict.
    assert k8s["state"] == "unknown" and k8s["verdict"] == "open"
    story = (await client.get(f"/v1/applications/{ids['app']}/story")).json()
    assert "Still open: Kubernetes" in story["read"]
    # A must-have nobody talked about shows nothing.
    assert (await story_row(client, ids, "Python backend services"))["discussed_not_shown"] is False


@pytest.mark.asyncio
async def test_a_strong_answer_raises_as_before_and_shows_no_discussed_line(client, app, session_factory, settings) -> None:
    user = await register_user(client, email="rina@g1strong.example.com", organization_name="G1 Strong")
    ids, model = await candidate(session_factory, settings, org_id=UUID(user["organization_id"]), user_id=UUID(user["user_id"]))
    await interview(session_factory, ids, model, STRONG)
    assert await state_of(session_factory, ids, "kubernetes") == "supported"
    k8s = await story_row(client, ids, "Kubernetes")
    assert k8s["discussed_not_shown"] is False and k8s["verdict"] == "shown"


# ───────────────────── the conflict stays with the recruiter, whatever arrives next


async def answer_screening(session_factory, ids, model: ScriptedModel, answer: str, requirement: str) -> None:
    """A screening question that was out before the interview is answered after it."""
    from recruiter_ai.domain.enums import ProcessingJobStatus, ScreeningSessionStatus
    from recruiter_ai.domain.models.candidate import CandidateProcessingJob
    from recruiter_ai.domain.models.investigation import (
        CandidateScreeningResponse, Investigation, ScreeningQuestion, ScreeningResponse, ScreeningSession)
    from recruiter_ai.twin.runtime import process_candidate_job
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

    async with session_factory() as s:
        job = (await s.execute(select(CandidateProcessingJob).where(
            CandidateProcessingJob.application_id == ids["app"]))).scalars().first()
        inv = Investigation(id=uuid4(), organization_id=ids["org"], hiring_goal_id=ids["goal"], application_id=ids["app"],
                            twin_run_id=job.twin_run_id, reason="Kubernetes is not established", method="screening",
                            status="waiting")
        s.add(inv)
        await s.flush()
        sess = ScreeningSession(id=uuid4(), organization_id=ids["org"], hiring_goal_id=ids["goal"], application_id=ids["app"],
                                investigation_id=inv.id, twin_run_id=job.twin_run_id, purpose="Kubernetes",
                                status=ScreeningSessionStatus.ACTIVE.value)
        s.add(sess)
        await s.flush()
        q = ScreeningQuestion(id=uuid4(), screening_session_id=sess.id, organization_id=ids["org"], application_id=ids["app"],
                              question_index=0, question_text="Tell us about Kubernetes in your last role.", reason="Kubernetes")
        s.add(q)
        await s.flush()
        s.add(CandidateScreeningResponse(id=uuid4(), investigation_id=inv.id, application_id=ids["app"], response_text=answer))
        s.add(ScreeningResponse(id=uuid4(), screening_question_id=q.id, screening_session_id=sess.id,
                                organization_id=ids["org"], application_id=ids["app"], response_text=answer))
        job.status = ProcessingJobStatus.QUEUED.value
        job.current_stage = "evaluating_response"
        await s.commit()
        job_id = job.id
    key = f"R{await requirement_number(session_factory, ids, requirement)}"
    model.screening = [{"requirement_key": key, "proposed_state": "supported", "verbatim_text": answer}]
    await process_candidate_job(session_factory, gateway_of(model),
                                EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), job_id, arq_pool=None)


@pytest.mark.asyncio
async def test_a_screening_answer_after_the_interview_never_settles_a_disagreement(client, app, session_factory, settings) -> None:
    user = await register_user(client, email="rina@g1later.example.com", organization_name="G1 Later")
    ids, model = await candidate(session_factory, settings, SHOWN, org_id=UUID(user["organization_id"]), user_id=UUID(user["user_id"]))
    await interview(session_factory, ids, model, DENIES, stance="denies")
    assert await state_of(session_factory, ids, "kubernetes") == "unknown"

    answer = "I ran the Kubernetes upgrades myself last year across 40 nodes."
    await answer_screening(session_factory, ids, model, answer, "Kubernetes")

    async with session_factory() as s:
        judgments = await TenantRepository(s, ids["org"]).get_judgments(ids["app"])
        k8s = next(j for j in judgments if j.requirement_id == ids["reqs"]["kubernetes"])
        # Still the recruiter's call: not settled by the answer, both quotes kept with their sources.
        assert k8s.state == "unknown"
        assert {c["source"] for c in k8s.contradictions if c.get("type") == ie.SOURCES_DISAGREE} == {"resume", "interview"}
    latest = (await decisions(session_factory, ids))[-1]
    assert latest.lane == "4"
    row = await story_row(client, ids, "Kubernetes")
    assert row["verdict"] == "mixed"
    step = (await client.get(f"/v1/applications/{ids['app']}")).json()["next_step"]
    assert step["who"] == "you"
