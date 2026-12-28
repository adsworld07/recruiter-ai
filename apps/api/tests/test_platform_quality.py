"""D78 / D79: the operator's quality dashboard.

- Pilot quality is read from what the product recorded: the Twin's first call
  against the recruiter's latest call that was not undone.
- Every count under 5 leaves the server as "fewer than 5"; nothing absent reads as 0.
- Internal (practice / demo) workspaces are left out, and the response says so.
- The benchmark trend shows uploaded live runs only, in time order, by commit.
- The 15 benchmark roles map onto the function taxonomy in one place, pinned to the rubrics.
- Staff only (404 / 401); no candidate data in any response.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select
from recruiter_ai.domain.models.benchmark import BenchmarkReport
from recruiter_ai.domain.models.user import User
from recruiter_ai.domain.recruiter_decisions import ACTIONS
from recruiter_ai.http.routes import benchmark as benchmark_route
from recruiter_ai.intelligence import function_taxonomy as ft
from recruiter_ai.platform import quality as q
from recruiter_ai.platform.benchmark import latest_live_by_family, trend

from tests import quality_support as qs
from tests.conftest import register_user

PASSWORD = "password123"
REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


# ── Pure: what one history means ───────────────────────────────────────────


def _facts(*histories, function=ft.SOFTWARE, org=None):
    """Build facts from in-memory histories, the way derive() reads database rows."""
    org = org or uuid4()
    apps, decisions, undone, failed, feedback = [], [], set(), set(), {}
    for steps in histories:
        app = q.AppRow(uuid4(), org, function, T0)
        apps.append(app)
        clock, last_twin, stack = T0, None, []
        for step in steps:
            clock += timedelta(minutes=step[2] if step[0] == "twin" and len(step) > 2 else 5)
            if step[0] in ("twin", "rejudge"):
                d = q.DecisionRow(
                    uuid4(), app.id, step[1], "twin", "review", clock, last_twin.id if step[0] == "rejudge" else None
                )
                last_twin = d
            elif step[0] == "recruiter":
                d = q.DecisionRow(uuid4(), app.id, ACTIONS[step[1]][1], "recruiter:u1", f"recruiter_{step[1]}", clock)
                stack.append(d)
            elif step[0] == "undo":
                undone.add(stack.pop().id)
                continue
            elif step[0] == "failed_read":
                failed.add(app.id)
                continue
            elif step[0] == "feedback":
                feedback[app.id] = feedback.get(app.id, 0) + 1
                continue
            decisions.append(d)
    return q.derive(apps, decisions, undone_ids=undone, failed_app_ids=failed, feedback_by_app=feedback)


def _tally(facts):
    t = q.Tally()
    for f in facts:
        t.add(f)
    return t


def test_an_undone_rejection_is_not_the_recruiters_call() -> None:
    [f] = _facts([("twin", "1"), ("recruiter", "reject"), ("undo",)])
    assert f.twin_first_lane == "1"
    assert f.recruiter_call is None
    assert (f.recruiter_decisions, f.recruiter_undone) == (1, 1)
    t = _tally([f])
    assert t.acted == 0 and t.lane1_rejected == 0


def test_undo_falls_back_to_the_recruiters_earlier_call() -> None:
    [f] = _facts([("twin", "3"), ("recruiter", "advance"), ("recruiter", "reject"), ("undo",)])
    assert f.recruiter_call == "advanced"


def test_an_interview_rejudgment_never_replaces_the_first_call() -> None:
    [f] = _facts([("twin", "2", 3), ("feedback",), ("rejudge", "1"), ("rejudge", "1"), ("recruiter", "advance")])
    assert f.twin_first_lane == "2"
    assert f.seconds_to_first_read == 180
    assert (f.rejudgments, f.rejudgments_changed_lane) == (2, 1)
    assert f.interview_feedback == 1
    t = _tally([f])
    # Lane 2 is the Twin leaving it open: a "Needs you" resolution, not agreement.
    assert t.called_and_acted == 0
    assert t.open_outcomes["2"]["advanced"] == 1
    assert t.not_lane1_advanced == 1


def test_a_hire_from_not_a_match_is_the_real_world_false_rejection() -> None:
    [f] = _facts([("twin", "3"), ("recruiter", "advance"), ("recruiter", "offer_made"), ("recruiter", "hired")])
    assert f.hired and f.recruiter_call == "advanced"
    t = _tally([f])
    assert t.hires["3"] == 1
    assert (t.lane3_advanced, t.lane3_acted) == (1, 1)
    assert (t.agreed, t.called_and_acted) == (0, 1)


def test_withdrawing_is_the_candidates_choice_not_the_recruiters_call() -> None:
    [f] = _facts([("twin", "1"), ("recruiter", "advance"), ("recruiter", "withdrew")])
    assert f.recruiter_call == "advanced"
    assert _tally([f]).agreed == 1


def test_every_recruiter_action_is_classified() -> None:
    # A new action must be named here: either a call on the person or the candidate's own choice.
    assert set(ACTIONS) == set(q.RECRUITER_CALL) | set(q.CANDIDATE_CHOICE)


def test_agreement_and_disagreement_counts() -> None:
    histories = (
        [[("twin", "1"), ("recruiter", "advance")]] * 6
        + [[("twin", "1"), ("recruiter", "reject")]] * 5
        + [[("twin", "3"), ("recruiter", "reject")]] * 7
        + [[("twin", "3"), ("recruiter", "advance")]] * 2
        + [[("twin", "4")]] * 3
        + [[("failed_read",)]]
    )
    t = _tally(_facts(*histories))
    assert (t.added, t.read, t.acted) == (24, 23, 20)
    assert (t.agreed, t.called_and_acted) == (13, 20)
    assert (t.lane1_rejected, t.lane1_acted) == (5, 11)
    assert (t.lane3_advanced, t.lane3_acted) == (2, 9)
    out = t.present()
    assert out["agreement"]["shown"] and out["agreement"]["count"] == 13 and out["agreement"]["of"] == 20
    lo, hi = out["agreement"]["wilson95"]
    assert lo < 0.65 < hi
    # Two lane-3 people advanced: a real number, hidden because it is under 5.
    assert out["not_a_match_recruiter_advanced"] == {"shown": False, "reason": "fewer_than_5_count", "of": 9}
    assert out["lane_mix"]["4"] == {"fewer_than": 5}
    assert out["needs_you_resolutions"]["4"]["undecided"] == {"fewer_than": 5}
    assert out["failed_reads"] == {"shown": False, "reason": "fewer_than_5_count", "of": 24}


def test_a_workspace_under_five_shows_no_number_under_five() -> None:
    small = _tally(_facts(*[[("twin", "1"), ("recruiter", "advance")]] * 3)).present()
    assert small["candidates_read"] == {"fewer_than": 5}
    assert small["agreement"] == {"shown": False, "reason": "fewer_than_5_cases"}
    assert small["median_time_to_first_read"] == {"shown": False, "reason": "fewer_than_5_cases"}
    _assert_no_small_numbers(small)


def test_nothing_absent_reads_as_zero() -> None:
    empty = q.Tally().present()
    assert empty["agreement"] == {"shown": False, "reason": "no_cases"}
    assert empty["median_time_to_first_read"] == {"shown": False, "reason": "no_cases"}
    assert empty["interview_rejudgments_changed_lane"] == {"shown": False, "reason": "no_cases"}
    _assert_no_small_numbers(empty)


def test_a_rate_whose_remainder_is_under_five_is_hidden() -> None:
    assert q.share_cell(38, 40) == {"shown": False, "reason": "fewer_than_5_rest", "of": 40}
    assert q.share_cell(35, 40)["shown"]
    assert q.count_cell(4) == {"fewer_than": 5} and q.count_cell(0) == {"fewer_than": 5} and q.count_cell(5) == {"n": 5}


def _assert_no_small_numbers(obj) -> None:
    """No count or rate numerator of 1-4 anywhere in a presented tally."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("n", "count") and isinstance(v, int):
                assert v >= 5, obj
            _assert_no_small_numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            _assert_no_small_numbers(v)


# ── The one mapping (Part C) ───────────────────────────────────────────────


def test_the_mapping_matches_the_benchmark_rubrics() -> None:
    rubrics = {}
    for path in (REPO / "evals" / "benchmark" / "rubrics").glob("*.yaml"):
        r = yaml.safe_load(path.read_text())
        rubrics[path.stem] = r
    assert set(q.BENCHMARK_ROLES) == set(benchmark_route.ROLE_CODES)
    for code, (family, function) in q.BENCHMARK_ROLES.items():
        if benchmark_route.ROLE_KEYS[code] not in rubrics:
            continue  # only the example roles ship with a rubric
        rubric = rubrics[benchmark_route.ROLE_KEYS[code]]
        assert rubric["family"] == family, code
        assert ft.canonical_function(rubric["function_label"]) == function, code
        assert function in ft.FUNCTIONS
    assert set(q.FAMILY_NAMES) == {fam for fam, _ in q.BENCHMARK_ROLES.values()}


def test_family_functions_and_what_is_not_benchmarked() -> None:
    fams = q.family_functions()
    assert fams["engineering"] == [ft.SOFTWARE, ft.DATA_ENG, ft.DATA_SCIENCE]
    assert fams["sales_business"] == [ft.SALES, ft.OPERATIONS]
    assert fams["startup"] == [ft.OPERATIONS]
    assert ft.PEOPLE in q.functions_not_benchmarked() and ft.SOFTWARE not in q.functions_not_benchmarked()


def test_side_by_side_pools_the_family_functions() -> None:
    eng = _facts(*[[("twin", "1"), ("recruiter", "advance")]] * 6, function=ft.SOFTWARE)
    eng += _facts(*[[("twin", "3"), ("recruiter", "reject")]] * 5, function=ft.DATA_ENG)
    eng += _facts(*[[("twin", "1"), ("recruiter", "reject")]] * 5, function=ft.DATA_ENG)
    agg = q.aggregate(eng, {})
    live = {"engineering": {"run_id": "bl-x", "commit": "abc1234", "outcome_agreement": {"count": 50, "of": 105}}}
    rows = {r["family"]: r for r in q.side_by_side(agg["_tallies"]["by_function"], live)}
    assert rows["engineering"]["pilot_agreement"]["count"] == 11 and rows["engineering"]["pilot_agreement"]["of"] == 16
    assert rows["engineering"]["benchmark"]["commit"] == "abc1234"
    assert rows["product_design"]["pilot_agreement"] == {"shown": False, "reason": "no_cases"}
    assert rows["product_design"]["benchmark"] is None


# ── Benchmark trend (Part A) ───────────────────────────────────────────────


def _fam(c, n, status="draft"):
    m = {"count": c, "of": n, "rate": c / n, "wilson95": [0.1, 0.9], "measured_against": {status: n}}
    return {"n": n, "outcome_agreement": m, "false_acceptance": m, "no_false_rejection": m}


def _run(run_id, created, *, live=True, mode="resume", commit="0123456789", status="draft"):
    return {
        "run_id": run_id,
        "mode": mode,
        "model": "live" if live else "fake-lexical",
        "mechanics_only": not live,
        "created_at": created,
        "git_commit": commit,
        "by_family": {"engineering": _fam(60, 105, status), "startup": _fam(10, 21, status)},
    }


def test_trend_is_live_runs_in_time_order_labelled_by_commit() -> None:
    runs = [
        _run("bl-b", "2026-12-20T00:00:00+00:00", commit="bbbbbbbbbb"),
        _run("bl-fake", "2026-12-19T00:00:00+00:00", live=False),
        _run("bl-a", "2026-12-18T00:00:00+00:00", commit="aaaaaaaaaa"),
        _run("bl-i", "2026-12-21T00:00:00+00:00", mode="resume_interview"),
    ]
    t = trend(runs)
    assert t["live_runs"] == 3 and t["fake_runs_left_out"] == 1
    eng = t["modes"]["resume"]["engineering"]
    assert [p["run_id"] for p in eng] == ["bl-a", "bl-b"]
    assert [p["commit"] for p in eng] == ["aaaaaaa", "bbbbbbb"]
    assert eng[0]["labels"] == "draft"
    assert eng[0]["outcome_agreement"]["wilson95"] == [0.1, 0.9]
    assert "bl-fake" not in json.dumps(t)
    assert list(t["modes"]["resume_interview"]) == ["engineering", "startup"]


def test_labels_read_adjudicated_only_when_every_label_is() -> None:
    t = trend([_run("bl-a", "2026-12-18T00:00:00+00:00", status="adjudicated")])
    assert t["modes"]["resume"]["engineering"][0]["labels"] == "adjudicated"
    latest = latest_live_by_family(
        [_run("bl-a", "2026-12-18T00:00:00+00:00"), _run("bl-b", "2026-12-19T00:00:00+00:00")]
    )
    assert latest["engineering"]["run_id"] == "bl-b" and latest["engineering"]["labels"] == "draft"


# ── publish --upload (D79) ─────────────────────────────────────────────────


def test_upload_sends_the_credential_from_the_environment_and_never_prints_it(capsys) -> None:
    from evals.benchmark import publish

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["cookie"] = request.headers.get("cookie")
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(201, json={"run_id": "bl-x", "stored": True, "candidates": 21})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = publish.upload(b"{}", "https://app.example.invalid/", env={"RECRUITER_AI_SESSION": "sekret-session"}, client=client)
    assert out["run_id"] == "bl-x"
    assert seen["url"] == "https://app.example.invalid/api/v1/platform/benchmark/reports"
    assert seen["cookie"] == "recruiter_ai_session=sekret-session" and seen["auth"] is None

    publish.upload(b"{}", "https://app.example.invalid", env={"RECRUITER_AI_TOKEN": "sekret-token"}, client=client)
    assert seen["auth"] == "Bearer sekret-token"
    assert "sekret" not in capsys.readouterr().out


def test_upload_refuses_without_a_credential_or_over_plain_http() -> None:
    from evals.benchmark import publish

    with pytest.raises(publish.UploadFailed, match="Nothing was sent"):
        publish.upload(b"{}", "https://app.example.invalid", env={})
    with pytest.raises(publish.UploadFailed, match="https"):
        publish.upload(b"{}", "http://app.example.invalid", env={"RECRUITER_AI_SESSION": "s"})


def test_upload_reports_the_servers_reason_without_the_credential() -> None:
    from evals.benchmark import publish

    def handler(request):
        return httpx.Response(409, json={"detail": "bl-x is already uploaded."})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(publish.UploadFailed) as err:
        publish.upload(b"{}", "https://app.example.invalid", env={"RECRUITER_AI_SESSION": "sekret"}, client=client)
    assert "already uploaded" in str(err.value) and "sekret" not in str(err.value)

    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404, json={"detail": "Not Found"})))
    with pytest.raises(publish.UploadFailed, match="not a signed-in Recruiter AI owner"):
        publish.upload(b"{}", "https://app.example.invalid", env={"RECRUITER_AI_SESSION": "sekret"}, client=client)


# ── API: gate, exclusion, privacy ──────────────────────────────────────────


async def _login(client: AsyncClient, email: str) -> None:
    client.cookies.clear()
    r = await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text


async def _make_staff(session_factory, email: str, role: str) -> None:
    async with session_factory() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one()
        user.platform_role = role
        await db.commit()


ENDPOINTS = ("/v1/platform/quality", "/v1/platform/quality?period=all", "/v1/platform/benchmark/trend")


async def test_only_staff_reach_quality_and_trend(client: AsyncClient, session_factory) -> None:
    client.cookies.clear()
    for path in ENDPOINTS:
        assert (await client.get(path)).status_code == 401, path
    await register_user(client, email="recruiter@acme.example", organization_name="Acme")
    for path in ENDPOINTS:
        assert (await client.get(path)).status_code == 404, path
    await register_user(client, email="ops@recruiter-ai.example", organization_name="Recruiter AI Ops")
    await _make_staff(session_factory, "ops@recruiter-ai.example", "operator")
    await _login(client, "ops@recruiter-ai.example")
    for path in ENDPOINTS:
        assert (await client.get(path)).status_code == 200, path
    assert (await client.get("/v1/platform/quality?period=1y")).status_code == 422


async def test_pilot_quality_counts_pilots_and_leaves_practice_out(client: AsyncClient, session_factory) -> None:
    async with session_factory() as db:
        pilot = await qs.workspace(db, "Northwind Pilot")
        tiny = await qs.workspace(db, "Tiny Pilot")
        practice = await qs.workspace(db, "Recruiter AI Demo", account_status="internal")
        eng = await qs.role(db, pilot, "Backend Engineer", "Backend Engineering")
        sales = await qs.role(db, pilot, "Account Executive", "Sales")
        for _ in range(6):
            await qs.application(db, pilot, eng, [("twin", "1", 2), ("recruiter", "advance")])
        for _ in range(5):
            await qs.application(db, pilot, eng, [("twin", "3", 2), ("recruiter", "reject")])
        for _ in range(5):
            await qs.application(db, pilot, sales, [("twin", "1", 2), ("recruiter", "reject")])
        await qs.application(
            db,
            pilot,
            eng,
            [("twin", "3"), ("recruiter", "advance"), ("recruiter", "offer_made"), ("recruiter", "hired")],
        )
        old = datetime.now(UTC) - timedelta(days=60)
        for _ in range(5):
            await qs.application(db, pilot, eng, [("twin", "1"), ("recruiter", "advance")], added=old)
        tiny_role = await qs.role(db, tiny, "Designer", None)
        for _ in range(2):
            await qs.application(db, tiny, tiny_role, [("twin", "2")])
        demo_role = await qs.role(db, practice, "Demo role", "Sales")
        for _ in range(9):
            await qs.application(db, practice, demo_role, [("twin", "1"), ("recruiter", "advance")])
        await db.commit()

    await register_user(client, email="boss@recruiter-ai.example", organization_name="Recruiter AI HQ")
    await _make_staff(session_factory, "boss@recruiter-ai.example", "owner")
    await _login(client, "boss@recruiter-ai.example")

    body = (await client.get("/v1/platform/quality?period=30d")).json()
    assert body["excluded"]["workspaces"] == 1 and body["excluded"]["account_statuses"] == ["internal"]
    assert "Recruiter AI Demo" not in json.dumps(body)
    o = body["overall"]
    assert o["candidates_read"] == {"n": 19}
    assert o["agreement"]["count"] == 11 and o["agreement"]["of"] == 17
    assert (o["twin_advanced_recruiter_rejected"]["count"], o["twin_advanced_recruiter_rejected"]["of"]) == (5, 11)
    assert o["hires_by_first_lane"]["3"] == {"fewer_than": 5}
    funcs = {r["function"]: r for r in body["by_function"]}
    assert set(funcs) == {ft.SOFTWARE, ft.SALES, q.UNKNOWN_FUNCTION}
    # 11 of 12: the one disagreement is a cell under 5, so the rate is hidden too.
    assert funcs[ft.SOFTWARE]["agreement"] == {"shown": False, "reason": "fewer_than_5_rest", "of": 12}
    assert funcs[q.UNKNOWN_FUNCTION]["candidates_read"] == {"fewer_than": 5}
    ws = {r["name"]: r for r in body["by_workspace"]}
    assert ws["Tiny Pilot"]["candidates_added"] == {"fewer_than": 5}
    side = {r["family"]: r for r in body["side_by_side"]}
    assert side["engineering"]["benchmark"] is None
    assert side["engineering"]["pilot_agreement"]["of"] == 12

    everything = (await client.get("/v1/platform/quality?period=all")).json()
    assert everything["overall"]["candidates_read"] == {"n": 24}


async def test_the_trend_reads_uploaded_live_reports(client: AsyncClient, session_factory) -> None:
    async with session_factory() as db:
        for run_id, live, created in (
            ("bl-live-1", True, "2026-12-18"),
            ("bl-fake-1", False, "2026-12-19"),
            ("bl-live-2", True, "2026-12-20"),
        ):
            report = {
                "provenance": {"git_commit": f"{run_id}-commit"},
                "summary": {"by_family": {"engineering": _fam(60, 105)}},
            }
            db.add(
                BenchmarkReport(
                    run_id=run_id,
                    mode="resume",
                    model="live" if live else "fake-lexical",
                    mechanics_only=not live,
                    dataset_version="bench-v1",
                    candidates=105,
                    failed=0,
                    run_created_at=datetime.fromisoformat(created + "T00:00:00+00:00"),
                    report=report,
                )
            )
        await db.commit()
    await register_user(client, email="ops2@recruiter-ai.example", organization_name="Recruiter AI Ops")
    await _make_staff(session_factory, "ops2@recruiter-ai.example", "operator")
    await _login(client, "ops2@recruiter-ai.example")
    t = (await client.get("/v1/platform/benchmark/trend")).json()
    assert [p["run_id"] for p in t["modes"]["resume"]["engineering"]] == ["bl-live-1", "bl-live-2"]
    assert t["fake_runs_left_out"] == 1 and "draft" in t["labels_note"]
    side = {r["family"]: r for r in (await client.get("/v1/platform/quality")).json()["side_by_side"]}
    assert side["engineering"]["benchmark"]["run_id"] == "bl-live-2"
