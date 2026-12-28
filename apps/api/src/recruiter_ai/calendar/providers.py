"""Google Calendar and Microsoft Graph adapters (D28), plain httpx, no vendor SDKs.

What Recruiter AI does with a connected calendar, and nothing more:
- reads busy times (never event titles or attendees) to suggest free times;
- creates one event per confirmed interview on the interviewer's calendar,
  with workspace people as attendees and never the candidate (every candidate
  email is one a recruiter approved, D26);
- removes that event when the interview is cancelled, rescheduled or erased.

Errors are typed so callers can decide what is safe:
- CalendarAuthError: the grant is gone (revoked, expired); a person must reconnect.
- CalendarError: the provider definitely did not do it.
- CalendarUncertain: it may have. Event creation is idempotent on a stable
  key (Google: a client-chosen event id; Microsoft: transactionId), so a retry
  cannot create a second event.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx

from recruiter_ai.infra.settings import Settings

TIMEOUT = httpx.Timeout(15.0, connect=5.0)


class CalendarAuthError(Exception):
    """The stored grant no longer works; the person must reconnect."""


class CalendarError(Exception):
    """The provider definitely did not perform the request."""


class CalendarUncertain(Exception):
    """The provider may have performed the request."""


@dataclass(frozen=True)
class TokenGrant:
    access_token: str
    refresh_token: str | None
    scope: str = ""


@dataclass(frozen=True)
class Busy:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class EventSpec:
    key: str  # stable per interview: retries reuse it
    summary: str
    description: str
    start: datetime
    end: datetime
    attendees: list[str] = field(default_factory=list)
    location: str | None = None
    timezone: str = "UTC"  # the interview's own: what the invitation is written in


class CalendarProvider(Protocol):
    name: str
    label: str

    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str: ...
    async def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> TokenGrant: ...
    async def refresh(self, refresh_token: str) -> TokenGrant: ...
    async def account_email(self, access_token: str) -> str: ...
    async def busy(self, access_token: str, *, account_email: str, start: datetime, end: datetime) -> list[Busy]: ...
    async def create_event(self, access_token: str, spec: EventSpec) -> str: ...
    async def delete_event(self, access_token: str, event_id: str) -> None: ...
    async def revoke(self, refresh_token: str) -> None: ...


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _rfc3339(value: datetime) -> str:
    return _utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(value: str) -> datetime:
    value = value.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    # Graph returns up to 7 fractional digits; Python accepts at most 6.
    if "." in value:
        head, _, tail = value.partition(".")
        digits = "".join(ch for ch in tail if ch.isdigit())
        rest = tail[len(digits):]
        value = f"{head}.{digits[:6]}{rest}"
    return _utc(datetime.fromisoformat(value))


async def _request(method: str, url: str, *, creating: bool = False, **kwargs) -> httpx.Response:
    """One HTTP call. Connection failures are definite; anything after the
    request may have reached the provider is uncertain when creating."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            return await client.request(method, url, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise CalendarError(f"Could not reach the calendar provider ({type(exc).__name__})") from exc
    except httpx.HTTPError as exc:
        if creating:
            raise CalendarUncertain(f"No definite answer from the calendar provider ({type(exc).__name__})") from exc
        raise CalendarError(f"The calendar provider did not answer ({type(exc).__name__})") from exc


def _token_error(response: httpx.Response) -> Exception:
    try:
        code = response.json().get("error")
    except ValueError:
        code = None
    if code in ("invalid_grant", "unauthorized_client", "invalid_client", "interaction_required"):
        return CalendarAuthError(f"The calendar connection is no longer authorised ({code}).")
    return CalendarError(f"The calendar provider refused the token request (HTTP {response.status_code}).")


def _raise_for(response: httpx.Response, *, creating: bool = False) -> None:
    if response.is_success:
        return
    if response.status_code == 401:
        raise CalendarAuthError("The calendar provider no longer accepts this connection.")
    if creating and (response.status_code >= 500 or response.status_code == 429):
        raise CalendarUncertain(f"The calendar provider returned HTTP {response.status_code}.")
    raise CalendarError(f"The calendar provider returned HTTP {response.status_code}.")


# ---------------------------------------------------------------- Google


class GoogleCalendarProvider:
    name = "google"
    label = "Google Calendar"
    AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN = "https://oauth2.googleapis.com/token"
    REVOKE = "https://oauth2.googleapis.com/revoke"
    USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
    API = "https://www.googleapis.com/calendar/v3"
    SCOPES = (
        "openid email "
        "https://www.googleapis.com/auth/calendar.events "
        "https://www.googleapis.com/auth/calendar.freebusy"
    )

    def __init__(self, settings: Settings) -> None:
        self.client_id = settings.google_oauth_client_id or ""
        self.client_secret = (
            settings.google_oauth_client_secret.get_secret_value() if settings.google_oauth_client_secret else ""
        )

    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        return self.AUTH + "?" + urlencode({
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": self.SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })

    async def _token(self, data: dict[str, str]) -> TokenGrant:
        response = await _request("POST", self.TOKEN, data={
            **data, "client_id": self.client_id, "client_secret": self.client_secret,
        })
        if not response.is_success:
            raise _token_error(response)
        body = response.json()
        return TokenGrant(body["access_token"], body.get("refresh_token"), body.get("scope", ""))

    async def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> TokenGrant:
        return await self._token({
            "grant_type": "authorization_code", "code": code,
            "code_verifier": code_verifier, "redirect_uri": redirect_uri,
        })

    async def refresh(self, refresh_token: str) -> TokenGrant:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    async def account_email(self, access_token: str) -> str:
        response = await _request("GET", self.USERINFO, headers=self._auth(access_token))
        _raise_for(response)
        email = (response.json().get("email") or "").strip()
        if not email:
            raise CalendarError("Google did not return the account's email address.")
        return email

    async def busy(self, access_token: str, *, account_email: str, start: datetime, end: datetime) -> list[Busy]:
        response = await _request("POST", f"{self.API}/freeBusy", headers=self._auth(access_token), json={
            "timeMin": _rfc3339(start), "timeMax": _rfc3339(end), "items": [{"id": "primary"}],
        })
        _raise_for(response)
        calendar = (response.json().get("calendars") or {}).get("primary") or {}
        if calendar.get("errors"):
            raise CalendarError("Google could not read this calendar's busy times.")
        return [Busy(_parse(b["start"]), _parse(b["end"])) for b in calendar.get("busy", [])]

    @staticmethod
    def event_id(key: str) -> str:
        # Google event ids use base32hex (0-9, a-v); lowercase hex is a subset.
        return hashlib.sha256(key.encode()).hexdigest()

    async def create_event(self, access_token: str, spec: EventSpec) -> str:
        event_id = self.event_id(spec.key)
        payload = {
            "id": event_id,
            "summary": spec.summary,
            "description": spec.description,
            "start": {"dateTime": _rfc3339(spec.start), "timeZone": spec.timezone},
            "end": {"dateTime": _rfc3339(spec.end), "timeZone": spec.timezone},
            "attendees": [{"email": e} for e in spec.attendees],
            "reminders": {"useDefault": True},
        }
        if spec.location:
            payload["location"] = spec.location
        response = await _request(
            "POST", f"{self.API}/calendars/primary/events?sendUpdates=all",
            headers=self._auth(access_token), json=payload, creating=True,
        )
        if response.status_code == 409:
            # Already created by an earlier attempt with the same key.
            existing = await _request("GET", f"{self.API}/calendars/primary/events/{event_id}",
                                      headers=self._auth(access_token))
            if existing.is_success and existing.json().get("status") != "cancelled":
                return event_id
            raise CalendarError("An event with this interview's id exists but was cancelled.")
        _raise_for(response, creating=True)
        return response.json().get("id") or event_id

    async def delete_event(self, access_token: str, event_id: str) -> None:
        response = await _request(
            "DELETE", f"{self.API}/calendars/primary/events/{event_id}?sendUpdates=all",
            headers=self._auth(access_token),
        )
        if response.status_code in (404, 410):
            return
        _raise_for(response)

    async def revoke(self, refresh_token: str) -> None:
        try:
            await _request("POST", self.REVOKE, data={"token": refresh_token})
        except CalendarError:
            pass


# ------------------------------------------------------------- Microsoft


class MicrosoftCalendarProvider:
    name = "microsoft"
    label = "Microsoft Outlook"
    AUTHORITY = "https://login.microsoftonline.com/common/oauth2/v2.0"
    GRAPH = "https://graph.microsoft.com/v1.0"
    SCOPES = "offline_access User.Read Calendars.ReadWrite"
    BUSY_STATES = {"busy", "tentative", "oof"}

    def __init__(self, settings: Settings) -> None:
        self.client_id = settings.microsoft_oauth_client_id or ""
        self.client_secret = (
            settings.microsoft_oauth_client_secret.get_secret_value() if settings.microsoft_oauth_client_secret else ""
        )

    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        return f"{self.AUTHORITY}/authorize?" + urlencode({
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "response_mode": "query",
            "scope": self.SCOPES,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        })

    async def _token(self, data: dict[str, str]) -> TokenGrant:
        response = await _request("POST", f"{self.AUTHORITY}/token", data={
            **data, "client_id": self.client_id, "client_secret": self.client_secret, "scope": self.SCOPES,
        })
        if not response.is_success:
            raise _token_error(response)
        body = response.json()
        return TokenGrant(body["access_token"], body.get("refresh_token"), body.get("scope", ""))

    async def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> TokenGrant:
        return await self._token({
            "grant_type": "authorization_code", "code": code,
            "code_verifier": code_verifier, "redirect_uri": redirect_uri,
        })

    async def refresh(self, refresh_token: str) -> TokenGrant:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Prefer": 'outlook.timezone="UTC"'}

    async def account_email(self, access_token: str) -> str:
        response = await _request("GET", f"{self.GRAPH}/me?$select=mail,userPrincipalName",
                                  headers=self._auth(access_token))
        _raise_for(response)
        body = response.json()
        email = (body.get("mail") or body.get("userPrincipalName") or "").strip()
        if not email:
            raise CalendarError("Microsoft did not return the account's email address.")
        return email

    async def busy(self, access_token: str, *, account_email: str, start: datetime, end: datetime) -> list[Busy]:
        def stamp(v: datetime) -> dict[str, str]:
            return {"dateTime": _utc(v).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}

        response = await _request("POST", f"{self.GRAPH}/me/calendar/getSchedule", headers=self._auth(access_token),
                                  json={"schedules": [account_email], "startTime": stamp(start),
                                        "endTime": stamp(end), "availabilityViewInterval": 15})
        _raise_for(response)
        values = response.json().get("value") or []
        if not values or values[0].get("error"):
            raise CalendarError("Microsoft could not read this calendar's busy times.")
        out = []
        for item in values[0].get("scheduleItems", []):
            if (item.get("status") or "").lower() in self.BUSY_STATES:
                out.append(Busy(_parse(item["start"]["dateTime"]), _parse(item["end"]["dateTime"])))
        return out

    async def create_event(self, access_token: str, spec: EventSpec) -> str:
        def local(at: datetime) -> dict[str, str]:
            return {"dateTime": _utc(at).astimezone(ZoneInfo(spec.timezone)).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": spec.timezone}

        payload = {
            # Graph de-duplicates POSTs that carry the same transactionId.
            "transactionId": spec.key[:255],
            "subject": spec.summary,
            "body": {"contentType": "text", "content": spec.description},
            "start": local(spec.start),
            "end": local(spec.end),
            "attendees": [{"emailAddress": {"address": e}, "type": "required"} for e in spec.attendees],
        }
        if spec.location:
            payload["location"] = {"displayName": spec.location}
        response = await _request("POST", f"{self.GRAPH}/me/events", headers=self._auth(access_token),
                                  json=payload, creating=True)
        _raise_for(response, creating=True)
        event_id = response.json().get("id")
        if not event_id:
            raise CalendarUncertain("Microsoft accepted the event but returned no id.")
        return event_id

    async def delete_event(self, access_token: str, event_id: str) -> None:
        # Cancelling (organizer only) notifies attendees; fall back to delete.
        response = await _request("POST", f"{self.GRAPH}/me/events/{event_id}/cancel",
                                  headers=self._auth(access_token), json={"comment": "This interview was cancelled."})
        if response.status_code in (404, 410) or response.is_success:
            return
        response = await _request("DELETE", f"{self.GRAPH}/me/events/{event_id}", headers=self._auth(access_token))
        if response.status_code in (404, 410):
            return
        _raise_for(response)

    async def revoke(self, refresh_token: str) -> None:
        # Microsoft has no per-token revocation endpoint for this flow; the
        # stored token is deleted, and the person can remove the app in their account.
        return None


# ------------------------------------------------------------------ Fake


class FakeCalendarStore:
    """In-memory calendars for development and tests (CALENDAR_PROVIDER_MODE=fake)."""

    def __init__(self) -> None:
        self.busy: dict[str, list[Busy]] = {}
        self.events: dict[str, dict[str, object]] = {}
        self.revoked_refresh_tokens: set[str] = set()
        self.fail_next_create: Exception | None = None
        self.create_calls = 0

    def reset(self) -> None:
        self.__init__()


FAKE_STORE = FakeCalendarStore()


class FakeCalendarProvider:
    """Behaves like a provider without the network. The authorize URL points
    straight back at the callback with a code naming the account."""

    def __init__(self, name: str, store: FakeCalendarStore | None = None) -> None:
        self.name = name
        self.label = {"google": "Google Calendar", "microsoft": "Microsoft Outlook"}.get(name, name)
        self.store = store or FAKE_STORE

    def authorize_url(self, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        return redirect_uri + "?" + urlencode({"state": state, "code": f"fake:{self.name}:interviewer@example.com"})

    async def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str) -> TokenGrant:
        if not code.startswith("fake:"):
            raise CalendarAuthError("invalid_grant")
        email = code.split(":", 2)[2]
        # Each grant gets its own refresh token, as real providers do.
        return TokenGrant(f"access:{email}", f"refresh:{email}:{os.urandom(4).hex()}")

    async def refresh(self, refresh_token: str) -> TokenGrant:
        if refresh_token in self.store.revoked_refresh_tokens:
            raise CalendarAuthError("The calendar connection is no longer authorised (invalid_grant).")
        return TokenGrant(f"access:{refresh_token.split(':')[1]}", None)

    async def account_email(self, access_token: str) -> str:
        return access_token.split(":", 1)[1]

    async def busy(self, access_token: str, *, account_email: str, start: datetime, end: datetime) -> list[Busy]:
        return [b for b in self.store.busy.get(account_email.lower(), []) if b.start < end and b.end > start]

    async def create_event(self, access_token: str, spec: EventSpec) -> str:
        self.store.create_calls += 1
        if self.store.fail_next_create is not None:
            exc, self.store.fail_next_create = self.store.fail_next_create, None
            if isinstance(exc, CalendarUncertain):
                # The provider did create it, but the answer was lost.
                self.store.events.setdefault(spec.key, {"spec": spec, "owner": access_token.split(":", 1)[1]})
            raise exc
        self.store.events.setdefault(spec.key, {"spec": spec, "owner": access_token.split(":", 1)[1]})
        return f"fake-{hashlib.sha256(spec.key.encode()).hexdigest()[:16]}"

    async def delete_event(self, access_token: str, event_id: str) -> None:
        for key in list(self.store.events):
            if f"fake-{hashlib.sha256(key.encode()).hexdigest()[:16]}" == event_id:
                del self.store.events[key]

    async def revoke(self, refresh_token: str) -> None:
        self.store.revoked_refresh_tokens.add(refresh_token)


def provider_for(name: str, settings: Settings) -> CalendarProvider:
    if settings.calendar_provider_mode == "fake" and settings.app_env != "production":
        return FakeCalendarProvider(name)
    if name == "google":
        return GoogleCalendarProvider(settings)
    if name == "microsoft":
        return MicrosoftCalendarProvider(settings)
    raise ValueError(f"Unknown calendar provider: {name}")


def configured_providers(settings: Settings) -> list[str]:
    if settings.calendar_provider_mode == "fake" and settings.app_env != "production":
        return ["google", "microsoft"]
    out = []
    if (settings.google_oauth_client_id or "").strip() and settings.google_oauth_client_secret:
        out.append("google")
    if (settings.microsoft_oauth_client_id or "").strip() and settings.microsoft_oauth_client_secret:
        out.append("microsoft")
    return out
