"""D28: the Google and Microsoft adapters against recorded HTTP shapes.

No network: httpx.AsyncClient is pointed at a MockTransport. These pin the
parts that matter for safety: token errors become "reconnect", event creation
is idempotent on the interview's key, uncertain answers are reported as such,
and the candidate is never added by the adapter itself.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from recruiter_ai.calendar import providers as p
from recruiter_ai.infra.settings import Settings

_REAL_CLIENT = httpx.AsyncClient


@pytest.fixture
def settings_with_clients() -> Settings:
    return Settings(
        _env_file=None, app_env="test", google_oauth_client_id="gid", google_oauth_client_secret="gsecret",
        microsoft_oauth_client_id="mid", microsoft_oauth_client_secret="msecret",
    )


def route(monkeypatch, handler):
    calls: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    class Client(_REAL_CLIENT):  # type: ignore[misc,valid-type]
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(wrapped)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(p.httpx, "AsyncClient", Client)
    return calls


SPEC = p.EventSpec(
    key="recruiter-ai-interview-123", summary="Interview", description="d",
    start=datetime(2027, 1, 5, 5, 0, tzinfo=UTC), end=datetime(2027, 1, 5, 5, 45, tzinfo=UTC),
    attendees=["scheduler@example.com"], location="https://meet.example.com/x",
)


def test_authorize_urls_use_pkce_and_offline_access(settings_with_clients) -> None:
    g = urlparse(p.GoogleCalendarProvider(settings_with_clients).authorize_url(
        state="s", code_challenge="c", redirect_uri="https://app.example.com/cb"))
    q = parse_qs(g.query)
    assert q["access_type"] == ["offline"] and q["code_challenge_method"] == ["S256"] and q["state"] == ["s"]
    assert "calendar.events" in q["scope"][0] and "calendar.freebusy" in q["scope"][0]
    m = parse_qs(urlparse(p.MicrosoftCalendarProvider(settings_with_clients).authorize_url(
        state="s", code_challenge="c", redirect_uri="https://app.example.com/cb")).query)
    assert "offline_access" in m["scope"][0] and m["code_challenge_method"] == ["S256"]


async def test_revoked_grant_means_reconnect(monkeypatch, settings_with_clients) -> None:
    route(monkeypatch, lambda r: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(p.CalendarAuthError):
        await p.GoogleCalendarProvider(settings_with_clients).refresh("r")
    with pytest.raises(p.CalendarAuthError):
        await p.MicrosoftCalendarProvider(settings_with_clients).refresh("r")


async def test_google_busy_parses_and_reports_calendar_errors(monkeypatch, settings_with_clients) -> None:
    body = {"calendars": {"primary": {"busy": [{"start": "2027-01-05T04:00:00Z", "end": "2027-01-05T05:00:00Z"}]}}}
    calls = route(monkeypatch, lambda r: httpx.Response(200, json=body))
    busy = await p.GoogleCalendarProvider(settings_with_clients).busy(
        "tok", account_email="a@example.com", start=datetime(2027, 1, 5, tzinfo=UTC), end=datetime(2027, 1, 6, tzinfo=UTC))
    assert busy == [p.Busy(datetime(2027, 1, 5, 4, tzinfo=UTC), datetime(2027, 1, 5, 5, tzinfo=UTC))]
    assert json.loads(calls[0].content)["items"] == [{"id": "primary"}]
    route(monkeypatch, lambda r: httpx.Response(200, json={"calendars": {"primary": {"errors": [{"reason": "x"}]}}}))
    with pytest.raises(p.CalendarError):
        await p.GoogleCalendarProvider(settings_with_clients).busy(
            "tok", account_email="a@example.com", start=datetime(2027, 1, 5, tzinfo=UTC), end=datetime(2027, 1, 6, tzinfo=UTC))


async def test_google_create_is_idempotent_on_the_interview_key(monkeypatch, settings_with_clients) -> None:
    provider = p.GoogleCalendarProvider(settings_with_clients)
    expected_id = provider.event_id(SPEC.key)
    assert set(expected_id) <= set("0123456789abcdefghijklmnopqrstuv")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            payload = json.loads(request.content)
            assert payload["id"] == expected_id and payload["attendees"] == [{"email": "scheduler@example.com"}]
            assert "sendUpdates=all" in str(request.url)
            return httpx.Response(409, json={"error": {"message": "duplicate"}})
        return httpx.Response(200, json={"id": expected_id, "status": "confirmed"})

    route(monkeypatch, handler)
    assert await provider.create_event("tok", SPEC) == expected_id


async def test_google_server_error_on_create_is_uncertain(monkeypatch, settings_with_clients) -> None:
    route(monkeypatch, lambda r: httpx.Response(503))
    with pytest.raises(p.CalendarUncertain):
        await p.GoogleCalendarProvider(settings_with_clients).create_event("tok", SPEC)
    route(monkeypatch, lambda r: httpx.Response(400, json={"error": "bad"}))
    with pytest.raises(p.CalendarError):
        await p.GoogleCalendarProvider(settings_with_clients).create_event("tok", SPEC)


async def test_read_timeout_on_create_is_uncertain_but_connect_error_is_not(monkeypatch, settings_with_clients) -> None:
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    route(monkeypatch, timeout)
    with pytest.raises(p.CalendarUncertain):
        await p.GoogleCalendarProvider(settings_with_clients).create_event("tok", SPEC)

    def refused(request):
        raise httpx.ConnectError("refused", request=request)

    route(monkeypatch, refused)
    with pytest.raises(p.CalendarError):
        await p.GoogleCalendarProvider(settings_with_clients).create_event("tok", SPEC)


async def test_google_delete_tolerates_already_gone(monkeypatch, settings_with_clients) -> None:
    route(monkeypatch, lambda r: httpx.Response(410))
    await p.GoogleCalendarProvider(settings_with_clients).delete_event("tok", "abc")


async def test_microsoft_busy_and_create(monkeypatch, settings_with_clients) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getSchedule"):
            body = json.loads(request.content)
            assert body["schedules"] == ["a@example.com"]
            return httpx.Response(200, json={"value": [{"scheduleItems": [
                {"status": "busy", "start": {"dateTime": "2027-01-05T04:00:00.0000000"}, "end": {"dateTime": "2027-01-05T05:00:00.0000000"}},
                {"status": "free", "start": {"dateTime": "2027-01-05T06:00:00.0000000"}, "end": {"dateTime": "2027-01-05T07:00:00.0000000"}},
            ]}]})
        payload = json.loads(request.content)
        assert payload["transactionId"] == SPEC.key
        assert payload["attendees"] == [{"emailAddress": {"address": "scheduler@example.com"}, "type": "required"}]
        assert payload["start"] == {"dateTime": "2027-01-05T05:00:00", "timeZone": "UTC"}
        return httpx.Response(201, json={"id": "AAMk-1"})

    route(monkeypatch, handler)
    provider = p.MicrosoftCalendarProvider(settings_with_clients)
    busy = await provider.busy("tok", account_email="a@example.com", start=datetime(2027, 1, 5, tzinfo=UTC),
                               end=datetime(2027, 1, 5, tzinfo=UTC) + timedelta(days=1))
    assert busy == [p.Busy(datetime(2027, 1, 5, 4, tzinfo=UTC), datetime(2027, 1, 5, 5, tzinfo=UTC))]
    assert await provider.create_event("tok", SPEC) == "AAMk-1"


async def test_microsoft_cancel_falls_back_to_delete(monkeypatch, settings_with_clients) -> None:
    calls = route(monkeypatch, lambda r: httpx.Response(400) if r.method == "POST" else httpx.Response(204))
    await p.MicrosoftCalendarProvider(settings_with_clients).delete_event("tok", "AAMk-1")
    assert [c.method for c in calls] == ["POST", "DELETE"]


def test_configured_providers_follow_credentials(settings_with_clients) -> None:
    assert p.configured_providers(settings_with_clients) == ["google", "microsoft"]
    assert p.configured_providers(Settings(_env_file=None, app_env="test")) == []
    fake = Settings(_env_file=None, app_env="test", calendar_provider_mode="fake")
    assert p.configured_providers(fake) == ["google", "microsoft"]
    # Production never serves the fake calendar, whatever the setting says.
    assert p.configured_providers(Settings(_env_file=None, app_env="production", calendar_provider_mode="fake")) == []
