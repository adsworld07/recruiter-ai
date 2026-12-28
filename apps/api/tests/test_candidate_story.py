"""B-09: one story per candidate, and two to four side by side. Everything is
quoted or attributed; nothing says who to hire."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import seed
from tests.test_interview_brief import GOOD, ask, run, uploaded, Model
from tests.test_interviewer_link import judged
from recruiter_ai.domain.candidate_story import _read
from recruiter_ai.domain.models.evidence import CandidateEvidence
from recruiter_ai.domain.models.hiring import Requirement


async def quoted(session_factory, s, text: str, *, source: str = "resume", verified: bool = True) -> None:
    async with session_factory() as ss:
        req = (await ss.execute(select(Requirement).where(Requirement.hiring_goal_id == UUID(s["goal_id"])))).scalars().first()
        ss.add(CandidateEvidence(id=uuid4(), organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]), requirement_id=req.id,
                                 source_type=source, verbatim_text=text, state="supported", verified=verified,
                                 extraction_version="t", verifier_version="t"))
        await ss.commit()


async def rate(client, s, rating: int, who="Harper", note="ran it alone"):
    req = (await client.get(f"/v1/hiring-goals/{s['goal_id']}")).json()["requirements"][0]
    res = await client.post(f"/v1/applications/{s['app_id']}/feedback", json={
        "interviewer_name": who, "interview_type": "Technical", "interview_date": "2026-12-01", "recommendation": "recommend",
        "strengths": "Clear", "submit": True, "ratings": [{"requirement_id": req["id"], "name": req["name"], "rating": rating, "note": note}]})
    assert res.status_code in (200, 201), res.text


async def story(client, s) -> dict:
    res = await client.get(f"/v1/applications/{s['app_id']}/story")
    assert res.status_code == 200, res.text
    return res.json()


async def test_every_source_sits_side_by_side_for_one_requirement(client, session_factory) -> None:
    s = await seed(client, session_factory, "story1")
    await judged(session_factory, s, "supported")
    await quoted(session_factory, s, "Built billing in Python")
    await quoted(session_factory, s, "Three years of it", source="screening_response")
    await quoted(session_factory, s, "made up", verified=False)
    await rate(client, s, 4)
    note = await uploaded(client, s)
    await ask(client, note)
    await run(session_factory, note, Model(GOOD))
    out = await story(client, s)
    [row] = out["requirements"]
    assert row["name"] == "Python" and row["importance"] == "must_have" and row["verdict"] == "shown"
    assert row["resume"] == ["Built billing in Python"] and row["answers"] == ["Three years of it"]
    # D75: "ran it alone" does not say what they did, so the rating is their view, not counted.
    assert row["ratings"] == [{"interviewer": "Harper", "rating": 4, "label": "Strong", "note": "ran it alone", "counts": False}]
    assert row["said"][0]["quote"] == "I built the billing service in Python"
    assert out["read"] == "Shown: Python. Nothing on the list is still open." and out["open"] == []


async def test_disagreement_is_said_not_averaged(client, session_factory) -> None:
    s = await seed(client, session_factory, "story2")
    await judged(session_factory, s, "supported")
    # D75: a low rating flags a disagreement only when its note says, in words, what is missing.
    await rate(client, s, 1, note="Has not built a Python service; every example was in Java.")
    out = await story(client, s)
    assert out["requirements"][0]["verdict"] == "mixed"
    assert out["read"] == "The sources disagree on Python. That is worth settling before you decide."


async def test_someone_nobody_has_read_yet(client, session_factory) -> None:
    s = await seed(client, session_factory, "story3")
    out = await story(client, s)
    assert out["requirements"][0]["verdict"] == "open" and out["open"] == ["Python"]
    assert out["read"] == "Nothing on the list is shown yet. Still open: Python."


async def test_two_to_four_people_side_by_side_and_no_winner(client, session_factory) -> None:
    s = await seed(client, session_factory, "story4")
    await judged(session_factory, s, "supported")
    await rate(client, s, 4)
    other = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Ben B", "email": "b@example.com"})).json()["application_id"]
    url = f"/v1/hiring-goals/{s['goal_id']}/compare"
    res = await client.get(url, params={"ids": [s["app_id"], other]})
    assert res.status_code == 200, res.text
    out = res.json()
    assert [p["name"] for p in out["people"]] == ["Asha Testcase", "Ben B"]
    assert [p["requirements"][0]["verdict"] for p in out["people"]] == ["shown", "open"]
    assert out["people"][0]["recommendations"] == [{"interviewer": "Harper", "recommendation": "Recommend"}]
    assert not {"recommended", "winner", "rank", "score"} & set(str(out).replace("'", " ").split())
    assert (await client.get(url, params={"ids": [other]})).status_code == 422
    assert (await client.get(url, params={"ids": [s["app_id"]] * 2})).status_code == 422
    assert (await client.get(url, params={"ids": [s["app_id"], str(uuid4())]})).status_code == 404
    await register_user(client, email="x@story4o.example.com", organization_name="story4o")
    assert (await client.get(url, params={"ids": [s["app_id"], other]})).status_code == 404
    assert (await client.get(f"/v1/applications/{s['app_id']}/story")).status_code == 404


async def test_a_line_that_settles_nothing_is_not_shown_as_evidence(client, session_factory) -> None:
    """The reader may propose a line and the judge not accept it. Seen live: an
    unrelated job title quoted under Kafka, "Not settled yet"."""
    s = await seed(client, session_factory, "story-noise")
    await judged(session_factory, s, "unknown")
    await quoted(session_factory, s, "Backend Engineer, Tallyhut, 2014 - 2018")
    [r] = (await story(client, s))["requirements"]
    assert r["verdict"] == "open" and r["resume"] == []


async def test_a_list_mark_is_not_part_of_the_quote(client, session_factory) -> None:
    s = await seed(client, session_factory, "story-bullet")
    await judged(session_factory, s, "supported")
    await quoted(session_factory, s, "- Ran Python in production")
    [r] = (await story(client, s))["requirements"]
    assert r["resume"] == ["Ran Python in production"]


def test_a_settled_must_have_list_does_not_hide_an_open_nice_to_have() -> None:
    """Seen live: "Nothing on the list is still open" with Kafka open underneath."""
    def row(name, importance, verdict):
        return {"name": name, "importance": importance, "verdict": verdict}
    rows = [row("Python", "must_have", "shown"), row("Kafka", "nice_to_have", "open")]
    assert _read(rows) == "Shown: Python. Every must-have is settled. Nice-to-have still open: Kafka."
    rows[1]["verdict"] = "mixed"
    assert _read(rows) == "Shown: Python. Every must-have is settled. The sources disagree on a nice-to-have: Kafka."
    rows[1]["verdict"] = "shown"
    assert _read(rows) == "Shown: Python. Nothing on the list is still open."
    rows[0]["verdict"], rows[1]["verdict"] = "open", "open"
    assert _read(rows) == "Nothing on the list is shown yet. Still open: Python."


# ── D75 in the story: a rating is the interviewer's view; only a note that says what they did counts


async def test_a_rating_with_no_note_never_shows_or_fails_a_requirement(client, session_factory) -> None:
    for n, rating in enumerate((4, 1)):
        s = await seed(client, session_factory, f"story-d75-{n}")
        await judged(session_factory, s, "unknown")
        await rate(client, s, rating, note="")
        [row] = (await story(client, s))["requirements"]
        assert row["verdict"] == "open"  # never "Shown", never "Not met"
        assert row["ratings"] == [{"interviewer": "Harper", "rating": rating, "label": {4: "Strong", 1: "Weak"}[rating],
                                   "note": "", "counts": False}]


async def test_a_rating_whose_note_says_nothing_about_what_they_did_is_not_counted(client, session_factory) -> None:
    s = await seed(client, session_factory, "story-d75-vague")
    await judged(session_factory, s, "unknown")
    await rate(client, s, 4, note="Great candidate, very confident.")
    [row] = (await story(client, s))["requirements"]
    assert row["verdict"] == "open" and row["ratings"][0]["counts"] is False


async def test_a_rating_whose_note_says_what_they_did_counts_as_shown(client, session_factory) -> None:
    s = await seed(client, session_factory, "story-d75-shown")
    await judged(session_factory, s, "unknown")
    await rate(client, s, 4, note="Walked me through how they built and ran the billing service in Python.")
    [row] = (await story(client, s))["requirements"]
    assert row["verdict"] == "shown" and row["ratings"][0]["counts"] is True


async def test_a_negative_note_alone_never_reads_not_met(client, session_factory) -> None:
    s = await seed(client, session_factory, "story-d75-neg")
    await judged(session_factory, s, "unknown")
    await rate(client, s, 1, note="Has not built a Python service; every example was in Java.")
    [row] = (await story(client, s))["requirements"]
    assert row["verdict"] == "open" and row["ratings"][0]["counts"] is True
