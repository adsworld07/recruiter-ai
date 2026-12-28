"""B-10: a brief from a transcript. One rule above all: nothing is put in the
candidate's mouth. Every statement carries a quote found word for word in the
candidate's own turns, or it isn't in the brief."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import select, update

from tests.test_candidate_journey import register_user, seed
from tests.test_interviewer_link import judged
from recruiter_ai.domain.models.journey import InterviewBrief, InterviewNote
from recruiter_ai.intelligence import interview_brief as ib
from recruiter_ai.intelligence import transcript as tr
from recruiter_ai.llm.gateway import ProviderError, TransientProviderError

TALK = """Dev Rao: Have you run Python services in production?
Asha Testcase: Yes. I built the billing service in Python and ran it for three years.
Dev Rao: You clearly know Kubernetes inside out.
Asha Testcase: I haven't used Kubernetes myself. Our platform team did all of that.
Dev Rao: How would you approach a rewrite?
Asha Testcase: I would probably learn Rust for it.
"""


# ------------------------------------------------------------------- parsing


def said_by(text: str) -> list[tuple[str | None, str]]:
    return [(t.speaker, t.text) for t in tr.parse(text)]


def test_the_common_transcript_formats_give_the_same_turns() -> None:
    want = [("Dev Rao", "Hello there. How are you?"), ("Asha K", "Good, thanks.")]
    vtt = ("WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\n<v Dev Rao>Hello there.</v>\n\n2\n00:00:02.000 --> 00:00:03.000\n"
           "<v Dev Rao>How are you?</v>\n\n00:00:04.000 --> 00:00:05.000\n<v Asha K>Good, thanks.</v>\n")
    zoom = vtt.replace("<v Dev Rao>", "Dev Rao: ").replace("<v Asha K>", "Asha K: ").replace("</v>", "")
    srt = "1\n00:00:01,000 --> 00:00:02,000\nDev Rao: Hello there. How are you?\n\n2\n00:00:02,000 --> 00:00:03,000\nAsha K: Good, thanks.\n"
    txt = "Dev Rao: Hello there.\nHow are you?\nAsha K: Good, thanks."
    stamped = "[00:00:01] Dev Rao: Hello there. How are you?\n[00:00:04] Asha K: Good, thanks."
    otter = "Dev Rao  0:01\nHello there. How are you?\n\nAsha K  0:04\nGood, thanks.\n"
    for text in (vtt, zoom, srt, txt, stamped, otter):
        assert said_by(text) == want, text


def test_words_without_a_speaker_are_nobodys() -> None:
    assert said_by("Asha: I know Go.\n\nAnd Kubernetes too.") == [("Asha", "I know Go."), (None, "And Kubernetes too.")]
    assert {s for s, _ in said_by("1\n00:00:01,000 --> 00:00:02,000\nI know Go.\n")} == {None}


def test_a_colon_inside_an_answer_never_adds_words_to_the_candidate() -> None:
    assert ("Asha", "We used two things.") in said_by("Asha: We used two things.\nStack: Python and Go")


# ------------------------------------------------------------------ contract

REQS = [SimpleNamespace(id="r1", name="Python", description="", importance="must_have"),
        SimpleNamespace(id="r2", name="Kubernetes", description="", importance="must_have"),
        SimpleNamespace(id="r3", name="Rust", description="", importance="nice_to_have"),
        SimpleNamespace(id="r4", name="SQL", description="", importance="nice_to_have")]


def found(n, stance, quote, turn=0):
    return ib.Found(requirement=n, stance=stance, quote=quote, turn=turn)


def built(items, other=(), states=None, text=TALK):
    turns = tr.parse(text)
    return ib.compose(ib.BriefResult(items=list(items), other=list(other)), turns=turns, speaker="Asha Testcase", requirements=REQS,
                      states=states or {})


def row(content, name):
    return next(r for r in content["requirements"] if r["name"] == name)


def test_only_the_candidates_own_words_are_kept() -> None:
    content = built([
        found(1, "shows", "I built the billing service in Python", 1),
        found(2, "shows", "You clearly know Kubernetes inside out.", 2),  # the interviewer said it
        found(2, "shows", "I have run Kubernetes for years", 3),  # nobody said it
        found(4, "shows", "billing service in Python and SQL", 1),  # one word added
    ])
    [q] = row(content, "Python")["said"]
    assert q["quote"] == "I built the billing service in Python" and q["stance"] == "shows"
    assert q["asked"] == "Have you run Python services in production?"
    assert row(content, "Kubernetes")["said"] == [] and row(content, "SQL")["said"] == []
    assert content["not_discussed"] == ["Kubernetes", "Rust", "SQL"]


def test_a_denial_or_a_wish_is_never_shown_as_experience() -> None:
    content = built([
        found(2, "shows", "I haven't used Kubernetes myself.", 3),
        found(3, "shows", "I would probably learn Rust for it.", 5),
        found(1, "denies", "I built the billing service in Python", 1),
    ])
    assert [row(content, n)["said"][0]["stance"] for n in ("Python", "Kubernetes", "Rust")] == ["mentioned"] * 3


def test_where_the_resume_and_the_conversation_differ() -> None:
    items = [found(1, "shows", "I built the billing service in Python", 1), found(2, "denies", "I haven't used Kubernetes myself.", 3)]
    content = built(items, states={"r1": "unknown", "r2": "supported"})
    assert row(content, "Python")["difference"] == "The resume doesn't show this."
    assert row(content, "Kubernetes")["difference"] == "The resume says otherwise."
    assert "Python" in content["draft"]["strengths"] and "Kubernetes" in content["draft"]["concerns"]
    assert "Rust" in content["draft"]["observations"]  # not discussed
    assert [q["about"] for q in content["next_questions"]] == ["Rust", "SQL"]


def test_a_claim_the_conversation_left_open_is_not_called_unsettled_by_the_resume() -> None:
    """Seen live: "The resume doesn't settle it" under something the resume claims."""
    out = built([found(3, "mentioned", "I would probably learn Rust for it", 5)], states={"r3": "supported"})
    [why] = [q["why"] for q in out["next_questions"] if q["about"] == "Rust"]
    assert why == "The resume says so, but the interview left it open."


def test_private_life_stays_out_of_the_brief() -> None:
    text = "Dev: Hi, tell me more.\nAsha Testcase: I'm married with two kids so I like mornings. I also ran our hiring for a year."
    content = built([found(1, "shows", "I'm married with two kids so I like mornings.", 1)], text=text, other=[
        ib.Topic(topic="Family", quote="I'm married with two kids", turn=1),
        ib.Topic(topic="Hiring for the team", quote="I also ran our hiring for a year.", turn=1)])
    assert [t["topic"] for t in content["also_discussed"]] == ["Hiring for the team"]
    assert "married" not in str(content)


def test_a_long_interview_is_read_in_parts_and_never_without_limit() -> None:
    text = "\n".join(f"Dev: Question {n}?\nAsha Testcase: {'answer ' * 200}" for n in range(400))
    parts, complete = ib.parts(tr.parse(text), "Asha Testcase")
    assert len(parts) == ib.MAX_PARTS and complete is False
    assert all(len(p) <= ib.PART_CHARS for p in parts)
    assert "[1] Candidate:" in parts[0] and "[0] Interviewer:" in parts[0] and "Asha" not in parts[0]


# --------------------------------------------------------------------- flow


class Model:
    """Returns what it is told to, or raises it."""

    def __init__(self, *answers):
        self.answers, self.seen = list(answers), []

    async def complete_structured(self, *, task, messages, response_model=None):
        self.seen.append("\n".join(m.text for m in messages))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return SimpleNamespace(output=a)


GOOD = ib.BriefResult(items=[found(1, "shows", "I built the billing service in Python", 1)])


async def uploaded(client, s, text=TALK, **form) -> dict:
    res = await client.post(f"/v1/applications/{s['app_id']}/notes/upload", files={"file": ("talk.txt", text.encode(), "text/plain")}, data=form)
    assert res.status_code == 201, res.text
    return res.json()


async def ask(client, note, speaker="Asha Testcase", consent=True):
    return await client.post(f"/v1/notes/{note['id']}/brief", json={"candidate_speaker": speaker, "consent_confirmed": consent})


async def run(session_factory, note, model):
    async with session_factory() as ss:
        brief = (await ss.execute(select(InterviewBrief.id).where(InterviewBrief.note_id == UUID(note["id"])))).scalar_one()
    await ib.build_interview_brief({"session_factory": session_factory, "llm_gateway": model}, brief)


async def note_of(client, s) -> dict:
    return (await client.get(f"/v1/applications/{s['app_id']}/notes")).json()[0]


async def test_the_recruiter_says_who_is_who_and_confirms_consent(client, session_factory, app) -> None:
    s = await seed(client, session_factory, "brief1")
    await judged(session_factory, s, "unknown")
    note = await uploaded(client, s)
    assert [x["name"] for x in note["speakers"]] == ["Dev Rao", "Asha Testcase"] and note["likely_candidate"] == "Asha Testcase"
    assert (await ask(client, note, consent=False)).status_code == 422
    assert (await ask(client, note, speaker="Somebody")).status_code == 422
    res = await ask(client, note)
    assert res.status_code == 202 and res.json()["brief"]["status"] == "queued", res.text
    assert app.state.arq_pool.enqueue_job.await_args.args[0] == "build_interview_brief"
    model = Model(GOOD)
    await run(session_factory, note, model)
    [prompt] = model.seen
    assert "Asha" not in prompt and "Dev Rao" not in prompt
    shown = await note_of(client, s)
    assert shown["consent_confirmed"] is True and shown["candidate_speaker"] == "Asha Testcase"
    brief = shown["brief"]
    assert brief["status"] == "ready" and brief["outdated"] is False
    assert brief["content"]["requirements"][0]["said"][0]["quote"] == "I built the billing service in Python"
    assert brief["content"]["requirements"][0]["difference"] == "The resume doesn't show this."
    # It changes no evaluation: the person is exactly where they were.
    app_out = (await client.get(f"/v1/applications/{s['app_id']}")).json()
    assert app_out["next_step"] is not None and app_out.get("current_lane") is None


async def test_a_name_that_only_looks_close_is_not_suggested(client, session_factory) -> None:
    s = await seed(client, session_factory, "brief2")
    note = await uploaded(client, s, text=TALK.replace("Asha Testcase:", "Asha T:"))
    assert note["likely_candidate"] is None
    nameless = await uploaded(client, s, text="I know Python.\n\nYou do?")
    assert nameless["speakers"] == [] and (await ask(client, nameless, speaker="Asha")).status_code == 422


async def test_editing_the_transcript_marks_the_brief_outdated_and_asking_again_rebuilds(client, session_factory) -> None:
    s = await seed(client, session_factory, "brief3")
    note = await uploaded(client, s, consent_confirmed="true")
    assert note["consent_confirmed"] is True
    assert (await ask(client, note, consent=False)).status_code == 202  # already confirmed on upload
    await run(session_factory, note, Model(GOOD))
    edited = await client.patch(f"/v1/notes/{note['id']}", json={"title": "t", "body": TALK.replace("three years", "two years")})
    assert edited.json()["brief"]["outdated"] is True
    assert (await ask(client, note)).json()["brief"]["status"] == "queued"
    await run(session_factory, note, Model(GOOD))
    assert (await note_of(client, s))["brief"]["outdated"] is False


async def test_a_failure_is_said_plainly_and_blocks_nothing(client, session_factory) -> None:
    from arq import Retry

    s = await seed(client, session_factory, "brief4")
    note = await uploaded(client, s)
    await ask(client, note)
    with pytest.raises(Retry):
        await run(session_factory, note, Model(TransientProviderError("overloaded: secret detail")))
    assert (await note_of(client, s))["brief"]["status"] == "queued"
    await run(session_factory, note, Model(ProviderError("secret detail")))
    brief = (await note_of(client, s))["brief"]
    assert brief["status"] == "failed" and "secret" not in brief["error"]
    ok = await client.post(f"/v1/applications/{s['app_id']}/feedback", json={
        "interview_type": "Technical", "interview_date": "2026-12-01", "recommendation": "recommend", "strengths": "Clear"})
    assert ok.status_code in (200, 201), ok.text
    assert (await ask(client, note)).status_code == 202  # try again


async def test_a_brief_left_behind_by_a_dead_worker_is_picked_up(client, session_factory) -> None:
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock

    s = await seed(client, session_factory, "brief5")
    note = await uploaded(client, s)
    await ask(client, note)
    pool = AsyncMock()
    await ib.requeue_stuck_briefs({"session_factory": session_factory, "redis": pool})
    assert pool.enqueue_job.await_count == 0
    async with session_factory() as ss:
        await ss.execute(update(InterviewBrief).values(status="running", updated_at=datetime.now(UTC) - timedelta(hours=1)))
        await ss.commit()
    await ib.requeue_stuck_briefs({"session_factory": session_factory, "redis": pool})
    assert pool.enqueue_job.await_count == 1
    await run(session_factory, note, Model(GOOD))
    assert (await note_of(client, s))["brief"]["status"] == "ready"


async def test_another_workspace_cannot_reach_it_and_erasure_takes_it(client, session_factory) -> None:
    from recruiter_ai.domain.models.candidate import CandidateApplication

    s = await seed(client, session_factory, "brief6")
    note = await uploaded(client, s)
    await ask(client, note)
    await run(session_factory, note, Model(GOOD))
    async with session_factory() as ss:
        cid = (await ss.get(CandidateApplication, UUID(s["app_id"]))).candidate_id
    out = str((await client.get(f"/v1/candidates/{cid}/export")).json())
    assert "I built the billing service in Python" in out and "Asha Testcase" in out
    res = await client.post(f"/v1/candidates/{cid}/erase", json={"confirm": True})
    async with session_factory() as ss:
        brief = (await ss.execute(select(InterviewBrief))).scalar_one()
        n = (await ss.execute(select(InterviewNote))).scalar_one()
        assert res.status_code in (200, 202), res.text
        assert brief.content == {} and n.candidate_speaker is None and "billing" not in n.body
    await register_user(client, email="x@other.example.com", organization_name="other6")
    assert (await ask(client, note)).status_code == 404


def test_what_is_taken_back_in_the_next_breath_is_not_experience() -> None:
    text = "Dev: Python?\nAsha Testcase: I have written Python since the dinosaurs. Kidding, I read one chapter."
    content = built([found(1, "shows", "I have written Python since the dinosaurs.", 1)], text=text)
    assert row(content, "Python")["said"][0]["stance"] == "mentioned"
