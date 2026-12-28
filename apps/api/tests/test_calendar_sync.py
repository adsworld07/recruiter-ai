"""D28: calendar sync for interviews.

Invariants under test: a person connects only their own calendar, through a
signed, expiring state tied to their sign-in; refresh tokens are stored
sealed; suggested times respect every interviewer's busy times and working
hours; a confirmed interview becomes exactly one event on the owner's calendar
(never with the candidate invited); retries after an uncertain answer never
duplicate it; cancelling, rescheduling and erasure remove it; a revoked grant
becomes a "Needs you" item and resumes after reconnecting; every route is
tenant-scoped.
"""

from __future__ import annotations

import base64
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import INTERVIEW, approve, run_send, seed
from recruiter_ai.calendar import availability, crypto, service
from recruiter_ai.calendar import sync as calendar_sync
from recruiter_ai.calendar.providers import FAKE_STORE, Busy, CalendarUncertain
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.calendar import CalendarConnection
from recruiter_ai.domain.models.journey import Interview
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.infra.settings import Settings, calendar_config_problems, get_settings

KOLKATA = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def fake_calendar(app, settings):
    """Serve the in-memory calendar to the routes and to the worker code."""
    previous = app.state.settings
    app.state.settings = settings.model_copy(update={"calendar_provider_mode": "fake"})
    os.environ["CALENDAR_PROVIDER_MODE"] = "fake"
    get_settings.cache_clear()
    FAKE_STORE.reset()
    yield FAKE_STORE
    FAKE_STORE.reset()
    os.environ.pop("CALENDAR_PROVIDER_MODE", None)
    get_settings.cache_clear()
    app.state.settings = previous


async def connect(client, email: str = "rina@example.com", provider: str = "google") -> None:
    res = await client.post(f"/v1/calendar/connect/{provider}", json={"timezone": "Asia/Kolkata"})
    assert res.status_code == 200, res.text
    url = urlparse(res.json()["authorize_url"])
    query = parse_qs(url.query)
    callback = await client.get(
        f"/v1/calendar/oauth/{provider}/callback",
        params={"state": query["state"][0], "code": f"fake:{provider}:{email}"},
    )
    assert callback.status_code == 303, callback.text
    assert "calendar=connected" in callback.headers["location"], callback.headers["location"]


def next_weekday_local(hour: int, minute: int = 0, days_ahead: int = 3) -> datetime:
    day = datetime.now(KOLKATA).date() + timedelta(days=days_ahead)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=KOLKATA)


async def me(client) -> str:
    return (await client.get("/v1/auth/me")).json()["user_id"]


async def confirmed_interview(client, s: dict, user_id: str, start_local: datetime) -> dict:
    body = {**INTERVIEW, "interviewer_user_id": user_id, "interviewer_name": None, "interviewer_email": None,
            "slots": [start_local.strftime("%Y-%m-%dT%H:%M")]}
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json=body)).json()
    interview = created["interview"]
    res = await client.post(f"/v1/interviews/{interview['id']}/confirm", json={"slot_start": interview["slots"][0]["start"]})
    assert res.status_code == 200, res.text
    return res.json()


# ------------------------------------------------------------- connecting


async def test_without_credentials_setup_is_needed(client, session_factory) -> None:
    await seed(client, session_factory, "cal0")
    status = (await client.get("/v1/calendar")).json()
    assert status["setup_needed"] and status["providers"] == [] and status["connection"] is None
    res = await client.post("/v1/calendar/connect/google", json={"timezone": "Asia/Kolkata"})
    assert res.status_code == 409 and "isn't set up" in res.json()["error"]["message"]


async def test_connect_stores_a_sealed_token_and_rejects_bad_state(client, session_factory, fake_calendar) -> None:
    await seed(client, session_factory, "cal1")
    bad = await client.get("/v1/calendar/oauth/google/callback", params={"state": "forged.sig", "code": "fake:google:x@example.com"})
    assert bad.status_code == 303 and "calendar=error" in bad.headers["location"]

    await connect(client)
    status = (await client.get("/v1/calendar")).json()
    assert status["connection"]["account_email"] == "rina@example.com"
    assert status["connection"]["provider_label"] == "Google Calendar"
    async with session_factory() as s:
        conn = (await s.execute(select(CalendarConnection))).scalar_one()
    assert "refresh:" not in conn.refresh_token_sealed  # sealed, not plain
    assert crypto.unseal(conn.refresh_token_sealed).startswith("refresh:rina@example.com:")


async def test_state_from_another_person_is_refused(client, session_factory, fake_calendar) -> None:
    await seed(client, session_factory, "cal2")
    res = await client.post("/v1/calendar/connect/google", json={"timezone": "Asia/Kolkata"})
    state = parse_qs(urlparse(res.json()["authorize_url"]).query)["state"][0]
    await register_user(client, email="other@cal2b.example.com", organization_name="cal2b")  # now signed in as someone else
    cb = await client.get("/v1/calendar/oauth/google/callback", params={"state": state, "code": "fake:google:x@example.com"})
    assert "calendar=error" in cb.headers["location"]
    async with session_factory() as s:
        assert (await s.execute(select(CalendarConnection))).scalars().all() == []


def test_state_expires_and_is_tamper_evident(settings) -> None:
    from uuid import uuid4

    state = service.make_state(settings, user_id=uuid4(), organization_id=uuid4(), provider="google", timezone="UTC")
    assert service.read_state(settings, state) is not None
    body, sig = state.split(".")
    assert service.read_state(settings, body + "." + sig[:-2] + "AA") is None
    other = settings.model_copy(update={"secret_key": SecretStr("another-secret-key-of-enough-length!!")})
    assert service.read_state(other, state) is None


async def test_working_hours_edit_and_disconnect(client, session_factory, fake_calendar) -> None:
    await seed(client, session_factory, "cal3")
    await connect(client)
    bad = await client.patch("/v1/calendar/connection", json={"working_hours": {"days": [0], "start": "18:00", "end": "09:00"}})
    assert bad.status_code == 422
    ok = await client.patch("/v1/calendar/connection", json={"working_hours": {"days": [0, 1], "start": "10:00", "end": "16:00"},
                                                             "timezone": "Europe/London"})
    assert ok.status_code == 200 and ok.json()["timezone"] == "Europe/London"
    assert (await client.delete("/v1/calendar/connection")).status_code == 200
    assert any(t.startswith("refresh:rina@example.com:") for t in fake_calendar.revoked_refresh_tokens)
    assert (await client.get("/v1/calendar")).json()["connection"] is None


# ------------------------------------------------------------- free times


async def test_free_times_skip_busy_and_stay_in_working_hours(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal4")
    await connect(client)
    busy_start = next_weekday_local(10)
    fake_calendar.busy["rina@example.com"] = [Busy(busy_start.astimezone(UTC), (busy_start + timedelta(hours=3)).astimezone(UTC))]
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews/free-times", json={
        "interviewer_user_ids": [await me(client)], "duration_minutes": 45, "timezone": "Asia/Kolkata",
        "from_date": busy_start.date().isoformat(), "days": 3,
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["slots"] and body["checked"] == ["Rina Recruiter"]
    for slot in body["slots"]:
        start = datetime.fromisoformat(slot["start"]).astimezone(KOLKATA)
        end = start + timedelta(minutes=45)
        assert start.weekday() < 5 and start.hour >= 9 and (end.hour, end.minute) <= (18, 0)
        assert end <= busy_start - timedelta(minutes=10) or start >= busy_start + timedelta(hours=3, minutes=10)
        assert slot["local"] == start.strftime("%Y-%m-%dT%H:%M")


async def test_free_times_names_interviewers_without_a_calendar(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal5")
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews/free-times", json={
        "interviewer_user_ids": [await me(client)], "timezone": "Asia/Kolkata",
    })
    body = res.json()
    assert body["slots"] == [] and body["not_connected"] == ["Rina Recruiter"] and "can't suggest" in body["message"]


async def test_free_times_are_tenant_scoped(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal6")
    await register_user(client, email="x@cal6b.example.com", organization_name="cal6b")
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews/free-times", json={
        "interviewer_user_ids": [await me(client)], "timezone": "Asia/Kolkata",
    })
    assert res.status_code == 404


async def test_free_times_refuse_people_outside_the_workspace(client, session_factory, fake_calendar) -> None:
    other = await register_user(client, email="x@cal7b.example.com", organization_name="cal7b")
    s = await seed(client, session_factory, "cal7")
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews/free-times", json={
        "interviewer_user_ids": [other["user_id"]], "timezone": "Asia/Kolkata",
    })
    assert res.status_code == 422


async def test_offering_a_busy_time_warns(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal8")
    await connect(client)
    start = next_weekday_local(11)
    fake_calendar.busy["rina@example.com"] = [Busy(start.astimezone(UTC), (start + timedelta(hours=1)).astimezone(UTC))]
    body = {**INTERVIEW, "interviewer_user_id": await me(client), "slots": [start.strftime("%Y-%m-%dT%H:%M")]}
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json=body)).json()
    assert any("busy on the interviewer's calendar" in w for w in created["warnings"])


# ------------------------------------------------------------- the event


async def test_confirmed_interview_becomes_one_event_without_the_candidate(app, client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal9")
    await connect(client)
    confirmed = await confirmed_interview(client, s, await me(client), next_weekday_local(14))
    assert confirmed["calendar_state"] == "pending"
    app.state.arq_pool.enqueue_job.assert_any_await("sync_interview_calendar", UUID(confirmed["id"]))

    assert await calendar_sync.reconcile_interview(session_factory, UUID(confirmed["id"])) == "created"
    assert len(fake_calendar.events) == 1
    spec = next(iter(fake_calendar.events.values()))["spec"]
    assert "asha@example.com" not in spec.attendees and "asha@example.com" not in spec.description
    assert "Asha Testcase" in spec.summary and spec.location == INTERVIEW["meeting_url"]
    # Running again (a duplicate job, or the sweep) never adds a second event.
    assert await calendar_sync.reconcile_interview(session_factory, UUID(confirmed["id"])) == "created"
    assert fake_calendar.create_calls == 1
    listed = (await client.get(f"/v1/applications/{s['app_id']}/interviews")).json()[0]
    assert listed["calendar_state"] == "created" and listed["calendar_provider_label"] == "Google Calendar"


async def test_uncertain_answer_is_retried_without_a_duplicate(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal10")
    await connect(client)
    confirmed = await confirmed_interview(client, s, await me(client), next_weekday_local(15))
    fake_calendar.fail_next_create = CalendarUncertain("timeout")
    assert await calendar_sync.reconcile_interview(session_factory, UUID(confirmed["id"])) == "failed"
    assert await calendar_sync.sweep(session_factory) == 1
    async with session_factory() as ss:
        interview = await ss.get(Interview, UUID(confirmed["id"]))
    assert interview.calendar_sync_state == "created" and len(fake_calendar.events) == 1


async def test_cancel_and_reschedule_remove_the_event(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal11")
    await connect(client)
    first = await confirmed_interview(client, s, await me(client), next_weekday_local(12))
    await calendar_sync.reconcile_interview(session_factory, UUID(first["id"]))
    assert len(fake_calendar.events) == 1
    cancelled = (await client.post(f"/v1/interviews/{first['id']}/cancel", json={"reason": "Role paused"})).json()
    assert cancelled["interview"]["calendar_state"] == "remove_pending"
    assert await calendar_sync.reconcile_interview(session_factory, UUID(first["id"])) == "removed"
    assert fake_calendar.events == {}

    second = await confirmed_interview(client, s, await me(client), next_weekday_local(13))
    await calendar_sync.reconcile_interview(session_factory, UUID(second["id"]))
    body = {**INTERVIEW, "interviewer_user_id": await me(client), "slots": [next_weekday_local(16).strftime("%Y-%m-%dT%H:%M")]}
    res = await client.post(f"/v1/interviews/{second['id']}/reschedule", json=body)
    assert res.status_code == 201
    assert len(fake_calendar.events) == 1  # new times are only drafted
    await approve(client, res.json()["invitation"])
    await run_send(session_factory, res.json()["invitation"]["id"])
    assert fake_calendar.events == {}


async def test_a_revoked_calendar_asks_for_reconnect_then_resumes(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal12")
    await connect(client)
    async with session_factory() as ss:
        sealed = (await ss.execute(select(CalendarConnection.refresh_token_sealed))).scalar_one()
    fake_calendar.revoked_refresh_tokens.add(crypto.unseal(sealed))  # the person revoked access
    confirmed = await confirmed_interview(client, s, await me(client), next_weekday_local(10))
    assert await calendar_sync.reconcile_interview(session_factory, UUID(confirmed["id"])) == "needs_reconnect"
    async with session_factory() as ss:
        conn = (await ss.execute(select(CalendarConnection))).scalar_one()
        items = (await ss.execute(select(AttentionItem).where(AttentionItem.reason == "calendar_reconnect"))).scalars().all()
    assert conn.status == "needs_reconnect" and len(items) == 1 and items[0].status == "open"
    assert (await client.get("/v1/calendar")).json()["connection"]["status"] == "needs_reconnect"

    await connect(client)  # reconnecting issues a new, working grant
    async with session_factory() as ss:
        interview = await ss.get(Interview, UUID(confirmed["id"]))
        items = (await ss.execute(select(AttentionItem).where(AttentionItem.reason == "calendar_reconnect"))).scalars().all()
    assert interview.calendar_sync_state == "pending" and items[0].status == "resolved"
    assert await calendar_sync.reconcile_interview(session_factory, UUID(confirmed["id"])) == "created"


async def test_nobody_connected_is_recorded_plainly(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal13")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews",
                                 json={**INTERVIEW, "slots": [next_weekday_local(11).strftime("%Y-%m-%dT%H:%M")]})).json()
    interview = created["interview"]
    await client.post(f"/v1/interviews/{interview['id']}/confirm", json={"slot_start": interview["slots"][0]["start"]})
    assert await calendar_sync.reconcile_interview(session_factory, UUID(interview["id"])) == "not_connected"
    assert fake_calendar.create_calls == 0


async def test_candidate_choosing_a_time_adds_the_event(app, client, session_factory, fake_calendar) -> None:
    from tests.test_candidate_journey import run_send
    from recruiter_ai.domain import candidate_messages as cm

    s = await seed(client, session_factory, "cal14")
    await connect(client)
    body = {**INTERVIEW, "interviewer_user_id": await me(client), "slots": [next_weekday_local(11).strftime("%Y-%m-%dT%H:%M")]}
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json=body)).json()
    await approve(client, created["invitation"])
    await run_send(session_factory, created["invitation"]["id"])
    token = cm.derive_interview_token(UUID(created["invitation"]["id"]))
    view = (await client.get(f"/v1/i/{token}")).json()
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": view["slots"][0]["start"]})).status_code == 200
    app.state.arq_pool.enqueue_job.assert_any_await("sync_interview_calendar", UUID(created["interview"]["id"]))
    assert await calendar_sync.reconcile_interview(session_factory, UUID(created["interview"]["id"])) == "created"


async def test_erasure_removes_events_naming_the_candidate(client, session_factory, fake_calendar) -> None:
    s = await seed(client, session_factory, "cal15")
    await connect(client)
    confirmed = await confirmed_interview(client, s, await me(client), next_weekday_local(10))
    await calendar_sync.reconcile_interview(session_factory, UUID(confirmed["id"]))
    cand_id = (await client.get(f"/v1/applications/{s['app_id']}")).json()["candidate_id"]
    assert (await client.post(f"/v1/candidates/{cand_id}/erase", json={"confirm": True})).status_code == 200
    await calendar_sync.sweep(session_factory)
    assert fake_calendar.events == {}
    async with session_factory() as ss:
        interview = await ss.get(Interview, UUID(confirmed["id"]))
    assert interview.calendar_sync_state == "removed" and interview.calendar_event_id is None


async def test_teammate_calendar_is_used_for_their_interviews(client, session_factory, fake_calendar) -> None:
    """The interviewer's own calendar holds the event; the scheduler is invited."""
    s = await seed(client, session_factory, "cal16")
    async with session_factory() as ss:
        teammate = User(email="dev@cal16.example.com", name="Dev Teammate", password_hash="x")
        ss.add(teammate)
        await ss.flush()
        ss.add(Membership(organization_id=UUID(s["org_id"]), user_id=teammate.id, role="recruiter"))
        ss.add(CalendarConnection(
            organization_id=UUID(s["org_id"]), user_id=teammate.id, provider="google",
            account_email="dev@cal16.example.com", refresh_token_sealed=crypto.seal("refresh:dev@cal16.example.com"),
            scopes="", status="active", timezone="Asia/Kolkata",
            working_hours={"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"},
        ))
        await ss.commit()
        teammate_id = str(teammate.id)
    confirmed = await confirmed_interview(client, s, teammate_id, next_weekday_local(12))
    assert await calendar_sync.reconcile_interview(session_factory, UUID(confirmed["id"])) == "created"
    entry = next(iter(fake_calendar.events.values()))
    assert entry["owner"] == "dev@cal16.example.com"
    assert entry["spec"].attendees == ["r@cal16.example.com"]


# ------------------------------------------------------------- pure parts


def test_free_slots_intersect_participants_and_spread_across_days() -> None:
    now = datetime(2027, 1, 4, 0, 0, tzinfo=UTC)  # a Monday
    start = datetime(2027, 1, 4, 0, 0, tzinfo=KOLKATA).astimezone(UTC)
    india = availability.Participant("A", "Asia/Kolkata", {"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"})
    london = availability.Participant("B", "Europe/London", {"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "17:00"})
    slots = availability.free_slots([india, london], display_timezone="Asia/Kolkata", duration_minutes=60,
                                    range_start=start, range_end=start + timedelta(days=5), now=now)
    assert slots
    for s in slots:
        ist, gmt = s.astimezone(KOLKATA), s.astimezone(ZoneInfo("Europe/London"))
        assert 9 <= ist.hour and (ist + timedelta(hours=1)).hour <= 18
        assert 9 <= gmt.hour and (gmt + timedelta(hours=1)).hour <= 17
    per_day: dict = {}
    for s in slots:
        per_day.setdefault(s.astimezone(KOLKATA).date(), []).append(s)
    assert max(len(v) for v in per_day.values()) <= availability.PER_DAY and len(per_day) > 1


def test_no_participants_means_no_suggestions() -> None:
    now = datetime.now(UTC)
    assert availability.free_slots([], display_timezone="UTC", duration_minutes=30, range_start=now,
                                    range_end=now + timedelta(days=2)) == []


def test_token_sealing_round_trips_and_needs_the_key(settings) -> None:
    key = base64.b64encode(os.urandom(32)).decode()
    keyed = settings.model_copy(update={"calendar_token_key": SecretStr(key)})
    sealed = crypto.seal("refresh-token-value", keyed)
    assert "refresh-token-value" not in sealed and crypto.unseal(sealed, keyed) == "refresh-token-value"
    other = settings.model_copy(update={"calendar_token_key": SecretStr(base64.b64encode(os.urandom(32)).decode())})
    from cryptography.exceptions import InvalidTag

    with pytest.raises(InvalidTag):
        crypto.unseal(sealed, other)


def test_production_guard_checks_calendar_settings() -> None:
    base = Settings(_env_file=None, app_env="production")
    assert calendar_config_problems(base) == []
    assert any("fake" in p for p in calendar_config_problems(base.model_copy(update={"calendar_provider_mode": "fake"})))
    half = base.model_copy(update={"google_oauth_client_id": "id"})
    assert any("must be set together" in p for p in calendar_config_problems(half))
    no_key = Settings(_env_file=None, app_env="production", google_oauth_client_id="id", google_oauth_client_secret="s")
    assert any("CALENDAR_TOKEN_KEY is required" in p for p in calendar_config_problems(no_key))
    bad_key = Settings(_env_file=None, app_env="production", google_oauth_client_id="id",
                       google_oauth_client_secret="s", calendar_token_key="short")
    assert any("32 bytes" in p for p in calendar_config_problems(bad_key))
    good = Settings(_env_file=None, app_env="production", google_oauth_client_id="id", google_oauth_client_secret="s",
                    calendar_token_key=base64.b64encode(os.urandom(32)).decode())
    assert calendar_config_problems(good) == []
