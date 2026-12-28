"""Recruiter label review: the survey link that checks the benchmark's answer key.

Binding rules under test (design 2026-12-21, approved 2026-12-22):
- THE BLIND LOCK: Claude's draft for an item is never returned before that
  item's blind answer is stored, and a stored answer never changes.
- Every answer but N/A rests on at least one clicked resume line.
- "Not shown" splits into absent (2) and too little to tell (N/A, unknown).
- Answers save as they go and the survey resumes where it stopped.
- 404 for a bad, revoked or expired link; a finished link says so.
- Assignment spreads coverage until every candidate has two blind reviews.
- The export round-trips through `ground_truth finalize` to a candidate whose
  resume is adjudicated while the interview stays a draft.
- Staff only (404 customers, 401 signed out); owners change things.
- No public response ever carries the reviewer's name or email; erasure clears them.
"""

from __future__ import annotations

import csv
import io
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain.models.label_review import LabelReviewAnswer, LabelReviewInvite
from recruiter_ai.domain.models.platform import PlatformAuditEvent
from recruiter_ai.domain.models.user import User
from recruiter_ai.platform import label_review as lr

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

PASSWORD = "password123"
REVIEWER = {"name": "Sunita Rao", "email": "Sunita.Rao@hirefirm.example", "years": 9,
            "role_types": ["Backend engineering", "Data"], "consent": True}  # fmt: skip
P = "/v1/public/label-review"
S = "/v1/platform/label-reviews"
DS = lr.load_dataset()
BE = DS.roles["BE"]
CHOICE_OF_STATE = {
    "supported": "shown", "partially_supported": "partly", "absent": "not_shown_absent",
    "contradicted": "says_otherwise", "unknown": "not_shown_unknown", "not_assessable": "not_shown_unknown",
}  # fmt: skip
FUNCTION_CHOICE = {v: k for k, v in lr.FUNCTION_CHOICES.items()}


async def _staff(client, session_factory, email, role):
    await register_user(client, email=email, organization_name=f"{role} HQ", name=role)
    async with session_factory() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one()
        user.platform_role = role
        await db.commit()
    client.cookies.clear()
    assert (await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})).status_code == 200


async def _owner(client, session_factory):
    await _staff(client, session_factory, "owner@recruiter-ai.example", "owner")


async def _invite(client, candidate_ids=None, role="BE") -> tuple[str, dict]:
    body = {"role_code": role} | ({"candidate_ids": candidate_ids} if candidate_ids else {})
    res = await client.post(f"{S}/invites", json=body)
    assert res.status_code == 201, res.text
    data = res.json()
    return data["url"].rsplit("/review/", 1)[1], data


def _line_for(cid: str, text: str | None = None) -> int:
    lines = DS.candidates[cid]["lines"]
    if text:
        for i, line in enumerate(lines):
            if text in line:
                return i
    return next(i for i, line in enumerate(lines) if i > 0 and lr.line_text(line))


def _blind(cid: str, item: lr.Item, *, agree_with_claude: bool = True) -> dict:
    draft = DS.drafts[cid]
    if item.kind == "function":
        view = draft.function if agree_with_claude else ("different" if draft.function != "different" else "match")
        return {"candidate_id": cid, "item": item.key, "job_type": FUNCTION_CHOICE[view]}
    d = draft.resume[item.key]
    choice = CHOICE_OF_STATE[d["state"]] if agree_with_claude else ("partly" if d["state"] == "supported" else "shown")
    lines = [] if choice == "not_shown_unknown" else [_line_for(cid, (d["evidence"] or [None])[0])]
    return {"candidate_id": cid, "item": item.key, "choice": choice, "lines": lines}


async def _complete(client, token, cids, *, agree_with_claude=lambda cid, item: True, seen=None, who=REVIEWER) -> None:
    res = await client.post(f"{P}/{token}/about", json=who)
    assert res.status_code == 200, res.text
    for cid in cids:
        for item in BE.items:
            res = await client.post(
                f"{P}/{token}/answers", json=_blind(cid, item, agree_with_claude=agree_with_claude(cid, item))
            )
            assert res.status_code == 201, res.text
            if seen is not None:
                seen.append(res.text)
            if item.kind == "competency":
                same = agree_with_claude(cid, item)
                res = await client.post(f"{P}/{token}/verdicts", json={
                    "candidate_id": cid, "item": item.key, "verdict": "agree" if same else "disagree",
                    "reason": "" if same else "The resume shows more than that."})  # fmt: skip
                assert res.status_code == 200, res.text
        res = await client.post(f"{P}/{token}/overall", json={"candidate_id": cid, "advance": "yes"})
        assert res.status_code == 200, res.text


# ── the blind lock ──────────────────────────────────────────────────────────


async def test_claude_is_never_returned_before_the_blind_answer_is_stored(client: AsyncClient, session_factory) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    client.cookies.clear()
    cid, item = inv["candidate_ids"][0], BE.competencies[0]
    survey = (await client.get(f"{P}/{token}")).json()
    assert all(i["claude"] is None and i["answer"] is None for p in survey["candidates"] for i in p["items"])
    assert "draft_author" not in json.dumps(survey) and "Claude" not in json.dumps(survey)
    await client.post(f"{P}/{token}/about", json=REVIEWER)
    reveal = f"{P}/{token}/candidates/{cid}/items/{item.key}/claude"
    res = await client.get(reveal)
    assert res.status_code == 409 and "own answer first" in res.json()["error"]["message"]
    # Agree or Disagree before answering is refused too: there is nothing to agree with yet.
    res = await client.post(f"{P}/{token}/verdicts", json={"candidate_id": cid, "item": item.key, "verdict": "agree"})
    assert res.status_code == 409

    res = await client.post(f"{P}/{token}/answers", json=_blind(cid, item))
    assert res.status_code == 201
    saved = res.json()
    assert saved["answer"]["words"] and saved["claude"] == lr.claude_view(DS, cid, item.key)
    assert (await client.get(reveal)).json() == saved["claude"]
    again = (await client.get(f"{P}/{token}")).json()
    revealed = [(p["id"], i["key"]) for p in again["candidates"] for i in p["items"] if i["claude"] is not None]
    assert revealed == [(cid, item.key)]  # only the item answered; never its neighbours


async def test_a_saved_answer_is_locked_and_agree_never_changes_it(client: AsyncClient, session_factory) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    client.cookies.clear()
    cid, item = inv["candidate_ids"][0], BE.competencies[0]
    await client.post(f"{P}/{token}/about", json=REVIEWER)
    first = _blind(cid, item)
    assert (await client.post(f"{P}/{token}/answers", json=first)).status_code == 201
    changed = first | {"choice": "says_otherwise"}
    res = await client.post(f"{P}/{token}/answers", json=changed)
    assert res.status_code == 409 and "can't be changed" in res.json()["error"]["message"]
    res = await client.post(f"{P}/{token}/verdicts", json={"candidate_id": cid, "item": item.key, "verdict": "disagree",
                                                           "reason": "Too generous"})  # fmt: skip
    assert res.status_code == 200 and res.json()["answer"]["choice"] == first["choice"]
    assert res.json()["verdict"] == {"verdict": "disagree", "reason": "Too generous"}
    # The job-type row has no draft to reveal and nothing to agree with.
    fn = BE.items[0]
    assert (await client.post(f"{P}/{token}/answers", json=_blind(cid, fn))).json()["claude"] is None
    assert (await client.get(f"{P}/{token}/candidates/{cid}/items/function/claude")).status_code == 404


# ── evidence and the scale ──────────────────────────────────────────────────


async def test_every_answer_but_na_needs_a_clicked_resume_line(client: AsyncClient, session_factory) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    client.cookies.clear()
    cid, item = inv["candidate_ids"][0], BE.competencies[0]
    await client.post(f"{P}/{token}/about", json=REVIEWER)
    base = {"candidate_id": cid, "item": item.key}
    for choice in ("shown", "partly", "not_shown_absent", "says_otherwise"):
        res = await client.post(f"{P}/{token}/answers", json=base | {"choice": choice, "lines": []})
        assert res.status_code == 422 and "resume line" in res.text
    blank = next(i for i, t in enumerate(DS.candidates[cid]["lines"]) if not t.strip())
    for bad in ([blank], [10_000], [-1]):
        assert (
            await client.post(f"{P}/{token}/answers", json=base | {"choice": "shown", "lines": bad})
        ).status_code == 422
    assert (await client.post(f"{P}/{token}/answers", json=base | {"choice": "maybe", "lines": [1]})).status_code == 422
    n = _line_for(cid)
    res = await client.post(f"{P}/{token}/answers", json=base | {"choice": "shown", "lines": [n, n]})
    assert res.status_code == 201
    # The exact words of the line, without its bullet, once.
    assert res.json()["answer"]["evidence"] == [lr.line_text(DS.candidates[cid]["lines"][n])]


async def test_not_shown_maps_to_absent_or_unknown(client: AsyncClient, session_factory) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    client.cookies.clear()
    cid = inv["candidate_ids"][0]
    a, b = BE.competencies[0], BE.competencies[1]
    await client.post(f"{P}/{token}/about", json=REVIEWER)
    res = await client.post(f"{P}/{token}/answers", json={"candidate_id": cid, "item": a.key, "choice": "not_shown_absent",
                                                          "lines": [_line_for(cid)]})  # fmt: skip
    assert res.json()["answer"]["words"] == "Not shown: missing from a detailed history"
    res = await client.post(f"{P}/{token}/answers", json={"candidate_id": cid, "item": b.key, "choice": "not_shown_unknown",
                                                          "lines": [_line_for(cid)]})  # fmt: skip
    assert res.status_code == 201 and res.json()["answer"]["evidence"] == []  # N/A rests on no line
    async with session_factory() as db:
        rows = {r.item: r for r in (await db.execute(select(LabelReviewAnswer))).scalars()}
    assert (rows[a.key].rating, rows[a.key].na_reason, lr.answer_state(rows[a.key])) == ("2", None, "absent")
    assert (rows[b.key].rating, rows[b.key].na_reason, lr.answer_state(rows[b.key])) == ("NA", "unknown", "unknown")


def test_the_survey_reads_the_scale_as_ground_truth_does() -> None:
    from evals.benchmark import ground_truth as gt
    from evals.benchmark.labels import rating_to_state

    assert lr.SHEET_COLUMNS == gt.SHEET_COLUMNS and lr.EXTRA_SLOT == gt.EXTRA_SLOT
    for rating, na in (("5", None), ("4", None), ("3", None), ("2", None), ("1", None), ("NA", "unknown"),
                       ("NA", "not_assessable")):  # fmt: skip
        assert lr.rating_state(rating, na) == rating_to_state(rating if rating == "NA" else int(rating), na)
    assert {lr.rating_state(*v) for v in lr.CHOICES.values()} == {"supported", "partially_supported", "absent",
                                                                  "contradicted", "unknown"}  # fmt: skip
    # Claude's not_assessable reads "Can't be judged from a resume" (design section 9).
    assert lr.STATE_WORDS["not_assessable"] == "Can't be judged from a resume"


def test_nothing_in_the_survey_calls_a_model() -> None:
    for mod in ("recruiter_ai/platform/label_review.py", "recruiter_ai/http/routes/label_reviews.py"):
        src = (REPO_ROOT / "apps/api/src" / mod).read_text()
        for forbidden in ("recruiter_ai.llm", "gateway", "get_llm", "genai", "anthropic", "openai"):
            assert forbidden not in src, (mod, forbidden)


# ── answers are checked against the invite and the rubric ──────────────────


async def test_answers_must_belong_to_the_invite_and_the_rubric(client: AsyncClient, session_factory) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    client.cookies.clear()
    cid = inv["candidate_ids"][0]
    item = BE.competencies[0]
    res = await client.post(f"{P}/{token}/answers", json=_blind(cid, item))
    assert res.status_code == 409 and "about yourself" in res.text  # consent comes first
    bad_consent = REVIEWER | {"consent": False}
    assert (await client.post(f"{P}/{token}/about", json=bad_consent)).status_code == 422
    assert (await client.post(f"{P}/{token}/about", json=REVIEWER)).status_code == 200
    assert (await client.post(f"{P}/{token}/about", json=REVIEWER)).status_code == 409
    outsider = next(c for c in lr.role_candidates(DS, "BE") if c not in inv["candidate_ids"])
    assert (await client.post(f"{P}/{token}/answers", json=_blind(outsider, item))).status_code == 404
    other_role = lr.role_candidates(DS, "PM")[0]
    assert (
        await client.post(f"{P}/{token}/answers", json=_blind(cid, item) | {"candidate_id": other_role})
    ).status_code == 404
    pm_key = DS.roles["PM"].competencies[0].key
    assert (await client.post(f"{P}/{token}/answers", json=_blind(cid, item) | {"item": pm_key})).status_code == 404
    fn = {"candidate_id": cid, "item": "function", "job_type": "sideways"}
    assert (await client.post(f"{P}/{token}/answers", json=fn)).status_code == 422
    # The overall question waits until every question about the person is answered.
    res = await client.post(f"{P}/{token}/overall", json={"candidate_id": cid, "advance": "yes"})
    assert res.status_code == 409


# ── resuming, expiry, revoke ───────────────────────────────────────────────


async def test_answers_save_as_they_go_and_the_survey_resumes(client: AsyncClient, session_factory) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    client.cookies.clear()
    cid = inv["candidate_ids"][0]
    await client.post(f"{P}/{token}/about", json=REVIEWER)
    for item in BE.items[:3]:
        assert (await client.post(f"{P}/{token}/answers", json=_blind(cid, item))).status_code == 201
    # The tab closes; later the same link opens where they left off.
    survey = (await client.get(f"{P}/{token}")).json()
    assert survey["about_done"] is True and survey["progress"] == {"done": 0, "of": 5}
    first = survey["candidates"][0]
    assert [i["answer"] is not None for i in first["items"]] == [True, True, True, False, False, False]
    assert first["complete"] is False


async def test_bad_revoked_and_expired_links_are_404_and_a_finished_one_says_so(
    client: AsyncClient, session_factory
) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    t2, inv2 = await _invite(client)
    t3, inv3 = await _invite(client, inv["candidate_ids"])
    assert (await client.post(f"{S}/invites/{inv2['id']}/revoke")).json()["status"] == "revoked"
    async with session_factory() as db:
        row = await db.get(LabelReviewInvite, __import__("uuid").UUID(inv3["id"]))
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
    assert (await client.get(f"{S}")).json()["invites"][0]["status"] == "expired"
    client.cookies.clear()
    for t in ("not-a-real-token", t2, t3):
        res = await client.get(f"{P}/{t}")
        assert res.status_code == 404, t
        assert (await client.post(f"{P}/{t}/about", json=REVIEWER)).status_code == 404
    await _complete(client, token, inv["candidate_ids"])
    done = (await client.get(f"{P}/{token}")).json()
    assert done == {"status": "done", "answers": 5 * (len(BE.items) + 1)}
    assert (
        await client.post(f"{P}/{token}/answers", json=_blind(inv["candidate_ids"][0], BE.items[0]))
    ).status_code == 409
    # Extending brings an expired link back, for another 7 days by default.
    await _staff(client, session_factory, "owner2@recruiter-ai.example", "owner")
    res = await client.post(f"{S}/invites/{inv3['id']}/extend", json={})
    assert res.json()["status"] == "not_opened"
    assert datetime.fromisoformat(res.json()["expires_at"]) > datetime.now(UTC) + timedelta(days=6)
    assert (await client.post(f"{S}/invites/{inv2['id']}/extend", json={})).status_code == 409


# ── assignment ─────────────────────────────────────────────────────────────


def test_assignment_spreads_coverage_until_everyone_has_two() -> None:
    ids = lr.role_candidates(DS, "BE")
    completed: dict[str, int] = {}
    rounds = 0
    while min(completed.get(c, 0) for c in ids) < 2:
        chosen = lr.assign(ids, completed, {})
        assert len(chosen) == 5 == len(set(chosen))
        assert max(completed.get(c, 0) for c in chosen) <= min(completed.get(c, 0) for c in ids) + 1
        for c in chosen:
            completed[c] = completed.get(c, 0) + 1
        rounds += 1
    assert rounds == 5  # 11 candidates x 2 reviews = 22, in invites of 5
    assert max(completed.values()) <= 3
    # Two invites sent before anyone finishes do not get the same five.
    first = lr.assign(ids, {}, {})
    second = lr.assign(ids, {}, {c: 1 for c in first})
    assert not set(first) & set(second)


async def test_new_invites_go_to_the_least_reviewed_candidates(client: AsyncClient, session_factory) -> None:
    await _owner(client, session_factory)
    t1, i1 = await _invite(client)
    assert i1["candidate_ids"] == lr.role_candidates(DS, "BE")[:5] and i1["how"] == "fewest_reviews"
    _, i2 = await _invite(client)  # i1 not finished yet: still a different five
    assert not set(i1["candidate_ids"]) & set(i2["candidate_ids"])
    _, picked = await _invite(client, ["BE-V001", "BE-X001"])
    assert picked["candidate_ids"] == ["BE-V001", "BE-X001"] and picked["how"] == "chosen"
    for bad in (["PM-X001"], ["BE-X001", "BE-X001"], ["BE-X999"]):
        assert (await client.post(f"{S}/invites", json={"role_code": "BE", "candidate_ids": bad})).status_code == 422
    assert (await client.post(f"{S}/invites", json={"role_code": "ZZ"})).status_code == 404
    overview = (await client.get(S)).json()
    be = next(r for r in overview["roles"] if r["role_code"] == "BE")
    assert {c["id"]: c["pending"] for c in be["candidate_reviews"]}["BE-X001"] == 2
    async with session_factory() as db:
        actions = [e.action for e in (await db.execute(select(PlatformAuditEvent))).scalars()]
    assert actions.count("label_review.invite_created") == 3


# ── export, finalize, per-source metrics ───────────────────────────────────


async def test_export_round_trips_through_finalize_to_a_resume_adjudicated_candidate(
    client: AsyncClient, session_factory, tmp_path
) -> None:
    from evals.benchmark import ground_truth as gt
    from evals.benchmark.inputs import DATASET_DIR
    from evals.benchmark.labels import load_labels
    from evals.benchmark.metrics import _label_status
    from evals.benchmark.rubric import load_rubrics

    await _owner(client, session_factory)
    t1, inv = await _invite(client)
    cids = inv["candidate_ids"]
    t2, _ = await _invite(client, cids)
    t3, _ = await _invite(client, cids[:1])
    client.cookies.clear()
    await _complete(client, t1, cids)
    # The second recruiter disagrees with Claude (and so with the first recruiter) on one item of the first candidate.
    odd = (cids[0], BE.competencies[0].key)
    second = REVIEWER | {"name": "Arjun Mehta", "email": "arjun@agency.example"}
    await _complete(client, t2, cids, agree_with_claude=lambda cid, item: (cid, item.key) != odd, who=second)
    await _complete(client, t3, cids[:1], who=REVIEWER | {"name": "Kiran", "email": "kiran@agency.example"})
    await _owner_again(client, session_factory)

    res = await client.get(f"{S}/roles/BE/export")
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(res.text)))
    assert list(rows[0]) == gt.SHEET_COLUMNS
    assert {r["slot"] for r in rows if r["candidate_id"] == cids[0]} == {"A", "B", "extra"}
    assert {r["slot"] for r in rows if r["candidate_id"] == cids[1]} == {"A", "B"}
    assert len(rows) == 5 * 2 * len(BE.items) + len(BE.items)
    assert len({r["reviewer"] for r in rows}) == 3
    assert not any(REVIEWER["name"] in v or REVIEWER["email"].lower() in v.lower() for r in rows for v in r.values())
    assert {r["source"] for r in rows} == {"function", "resume"}  # resume only; no interview rows

    sheet = tmp_path / "be.csv"
    sheet.write_text(res.text)
    finals, report = gt.final_labels(load_labels(DATASET_DIR), load_rubrics(), gt.import_sheet(sheet), [])
    per = report["per_candidate"]
    assert per[cids[0]] == "open_disagreement"
    assert all(per[c] == "resume_adjudicated" for c in cids[1:])
    assert report["adjudicated_by_source"] == {"resume": 4, "interview": 0}
    f = finals[cids[1]]
    assert f.resume_status == "adjudicated" and f.labels_status == "draft" and f.reviewer_a.startswith("Recruiter ")
    assert f.interview == load_labels(DATASET_DIR)[cids[1]].interview
    assert _label_status([f], "resume") == {"adjudicated": 1} and _label_status([f], "resume_interview") == {"draft": 1}
    # Adjudicating the one disagreement verifies the first candidate's resume too.
    adj = gt.Adjudication(candidate_id=odd[0], source="resume", competency_key=odd[1], adjudicator="Founder",
                          rating=4, evidence_refs=["x"], reason="The first reading is right.")  # fmt: skip
    _, report = gt.final_labels(load_labels(DATASET_DIR), load_rubrics(), gt.import_sheet(sheet), [adj])
    assert report["per_candidate"][cids[0]] == "resume_adjudicated"

    results = (await client.get(f"{S}/roles/BE/results")).json()
    assert results["coverage"]["two_or_more"] == {"n": 5}
    assert results["coverage"]["one"] == {"fewer_than": 5}  # D78: a count under 5 is never shown
    # 29 of 30 A/B items agree; the one that doesn't is a cell under 5, so the rate is not shown (D78).
    assert results["recruiter_vs_recruiter"] == {"shown": False, "reason": "fewer_than_5_rest", "of": 5 * len(BE.items)}
    rc = results["recruiter_vs_claude"]
    assert rc["of"] == 11 * len(BE.competencies)
    assert [(d["candidate_id"], d["item"]) for d in results["disagreements"]] == [odd]
    assert results["disagreements"][0]["said"] == "disagree" and results["disagreements"][0]["reason"]
    assert "verifies nothing" in results["note"]
    assert results["would_advance"]


async def _owner_again(client, session_factory):
    client.cookies.clear()
    assert (
        await client.post("/v1/auth/login", json={"email": "owner@recruiter-ai.example", "password": PASSWORD})
    ).status_code == 200


# ── staff gate and privacy ─────────────────────────────────────────────────


async def test_staff_only_and_owners_change_things(client: AsyncClient, session_factory) -> None:
    paths = (S, f"{S}/roles/BE/results", f"{S}/roles/BE/export")
    client.cookies.clear()
    for p in paths:
        assert (await client.get(p)).status_code == 401
    assert (await client.post(f"{S}/invites", json={"role_code": "BE"})).status_code == 401
    await register_user(client, email="customer@acme.example", organization_name="Acme")
    for p in paths:
        assert (await client.get(p)).status_code == 404
    assert (await client.post(f"{S}/invites", json={"role_code": "BE"})).status_code == 404
    await _staff(client, session_factory, "op@recruiter-ai.example", "operator")
    for p in paths:
        assert (await client.get(p)).status_code == 200
    assert (await client.post(f"{S}/invites", json={"role_code": "BE"})).status_code == 403


async def test_no_public_response_carries_the_reviewer_and_erasure_clears_them(
    client: AsyncClient, session_factory
) -> None:
    await _owner(client, session_factory)
    token, inv = await _invite(client)
    client.cookies.clear()
    seen: list[str] = [(await client.get(f"{P}/{token}")).text]
    seen.append((await client.post(f"{P}/{token}/about", json=REVIEWER)).text)
    seen.append((await client.get(f"{P}/{token}")).text)
    await _complete_after_about(client, token, inv["candidate_ids"], seen)
    seen.append((await client.get(f"{P}/{token}")).text)
    blob = "\n".join(seen).lower()
    for secret in (REVIEWER["name"].lower(), REVIEWER["email"].lower(), "hirefirm", "backend engineering"):
        assert secret not in blob, secret

    await _owner_again(client, session_factory)
    staff_view = (await client.get(S)).json()["invites"][0]
    assert staff_view["reviewer"]["email"] == REVIEWER["email"].lower()  # staff see their own record
    res = await client.post(f"{S}/invites/{inv['id']}/erase", json={"reason": "Asked by email", "with_answers": False})
    assert res.status_code == 200 and res.json()["erased"] and res.json()["status"] == "revoked"
    after = json.dumps((await client.get(S)).json()).lower()
    assert REVIEWER["email"].lower() not in after and REVIEWER["name"].lower() not in after
    async with session_factory() as db:
        row = (await db.execute(select(LabelReviewInvite))).scalar_one()
        assert (row.reviewer_name, row.reviewer_email, row.reviewer_years, row.reviewer_role_types) == (None,) * 4
        kept = (await db.execute(select(LabelReviewAnswer))).scalars().all()
        assert len(kept) == 5 * (len(BE.items) + 1)  # answers stay, under the pseudonym only
        events = (
            (
                await db.execute(
                    select(PlatformAuditEvent).where(PlatformAuditEvent.action == "label_review.reviewer_erased")
                )
            )
            .scalars()
            .all()
        )
        assert len(events) == 1 and events[0].reason == "Asked by email"
    assert "Recruiter " in (await client.get(f"{S}/roles/BE/export")).text
    res = await client.post(f"{S}/invites/{inv['id']}/erase", json={"reason": "And the answers", "with_answers": True})
    async with session_factory() as db:
        assert (await db.execute(select(LabelReviewAnswer))).scalars().all() == []


async def _complete_after_about(client, token, cids, seen):
    for cid in cids:
        for item in BE.items:
            seen.append((await client.post(f"{P}/{token}/answers", json=_blind(cid, item))).text)
            if item.kind == "competency":
                seen.append((await client.get(f"{P}/{token}/candidates/{cid}/items/{item.key}/claude")).text)
                seen.append((await client.post(f"{P}/{token}/verdicts", json={"candidate_id": cid, "item": item.key,
                                                                              "verdict": "agree"})).text)  # fmt: skip
        seen.append((await client.post(f"{P}/{token}/overall", json={"candidate_id": cid, "advance": "maybe"})).text)


def test_the_api_image_ships_the_dataset_the_survey_reads() -> None:
    dockerfile = (REPO_ROOT / "apps/api/Dockerfile").read_text()
    for path in ("dataset/example/inputs", "dataset/example/labels", "dataset/example/manifest.yaml", "rubrics", "labels.py",
                 "rubric.py", "inputs.py"):  # fmt: skip
        assert path in dockerfile, path
    assert "RECRUITER_AI_BENCHMARK_DATA_DIR=/app/benchmark_data" in dockerfile
    compose = (REPO_ROOT / "docker-compose.yml").read_text()
    ci = (REPO_ROOT / ".github/workflows/ci.yml").read_text()
    assert "benchmark: ./evals/benchmark" in compose and "benchmark=./evals/benchmark" in ci


def test_the_same_person_through_two_invites_is_never_both_a_and_b() -> None:
    from types import SimpleNamespace as NS

    at = datetime(2026, 12, 22, tzinfo=UTC)

    def review(n, email):
        inv = NS(id=f"0000000{n}-0000-0000-0000-000000000000", reviewer_email=email, erased_at=None)
        answers = {i.key: NS(locked_at=at + timedelta(minutes=n), source="function" if i.kind == "function" else "resume",
                             function_view="match", rating="4", na_reason=None, evidence_refs=["x"], verdict=None,
                             reason=None) for i in BE.items}  # fmt: skip
        return inv, {"BE-X001": answers}

    placed = lr.slots(BE, [review(1, "a@x.example"), review(2, "A@X.example "), review(3, "b@x.example")])
    assert [s for s, *_ in placed["BE-X001"]] == ["A", "extra", "B"]
