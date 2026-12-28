"""D31: read a partner's own Greenhouse account (Harvest API v3).

Greenhouse retired Harvest v1/v2 (API keys) on 2026-08-31; v3 uses OAuth client
credentials. A Site Admin creates "Harvest V3 (OAuth)" credentials with the
list scopes for jobs, applications, candidates and attachments, and an admin
pastes the Client ID and Client Secret into Recruiter AI. Read-only: Recruiter AI never
writes to Greenhouse.

`transport` lets tests drive the client with recorded responses
(httpx.MockTransport); production uses the network.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from recruiter_ai.infra.settings import Settings, get_settings

TOKEN_URL = "https://auth.greenhouse.io/token"
API_BASE = "https://harvest.greenhouse.io"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_PAGES = 20  # 20 x 500 = 10,000 rows: far more than one job's pipeline in the pilot

_AAD = b"recruiter-ai:ats-credential:greenhouse:v1"
_PREFIX = "v1:"


class GreenhouseError(Exception):
    """A plain-language reason, safe to show a recruiter."""


def _key(settings: Settings) -> bytes:
    # The same key material as calendar tokens (D28), bound to a different purpose by the AAD.
    from recruiter_ai.calendar.crypto import _key as calendar_key

    return calendar_key(settings)


def seal(client_id: str, client_secret: str, settings: Settings | None = None) -> str:
    nonce = os.urandom(12)
    plain = json.dumps({"client_id": client_id, "client_secret": client_secret}).encode()
    return _PREFIX + base64.urlsafe_b64encode(nonce + AESGCM(_key(settings or get_settings())).encrypt(nonce, plain, _AAD)).decode()


def unseal(value: str, settings: Settings | None = None) -> tuple[str, str]:
    if not value.startswith(_PREFIX):
        raise GreenhouseError("The saved Greenhouse credentials can't be read. Connect Greenhouse again.")
    raw = base64.urlsafe_b64decode(value[len(_PREFIX):])
    data = json.loads(AESGCM(_key(settings or get_settings())).decrypt(raw[:12], raw[12:], _AAD))
    return data["client_id"], data["client_secret"]


def hint(client_id: str) -> str:
    return client_id.strip()[-4:] or "????"


def _next_url(response: httpx.Response) -> str | None:
    """The next page, from the Link header (rel="next")."""
    link = response.headers.get("link") or response.headers.get("Link")
    if not link:
        return None
    for part in link.split(","):
        m = re.match(r'\s*<([^>]+)>\s*;\s*rel="?next"?', part)
        if m:
            return m.group(1)
    return None


@dataclass
class GreenhouseClient:
    client_id: str
    client_secret: str
    transport: httpx.AsyncBaseTransport | None = None
    _token: str | None = field(default=None, init=False)
    _token_expiry: float = field(default=0.0, init=False)

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=self.transport, follow_redirects=True)

    async def _access_token(self, client: httpx.AsyncClient) -> str:
        if self._token and time.monotonic() < self._token_expiry - 60:
            return self._token
        try:
            res = await client.post(
                TOKEN_URL,
                auth=(self.client_id, self.client_secret),
                data={"grant_type": "client_credentials"},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError as exc:
            raise GreenhouseError("Greenhouse could not be reached. Try again in a minute.") from exc
        if res.status_code in (400, 401, 403):
            raise GreenhouseError(
                "Greenhouse did not accept these credentials. Check the Client ID and Client Secret of your "
                "Harvest V3 (OAuth) credentials."
            )
        if not res.is_success:
            raise GreenhouseError(f"Greenhouse could not sign Recruiter AI in (status {res.status_code}). Try again later.")
        body = res.json()
        self._token = body.get("access_token")
        if not self._token:
            raise GreenhouseError("Greenhouse sent no access token. Try again later.")
        self._token_expiry = time.monotonic() + float(body.get("expires_in") or 3600)
        return self._token

    async def _get(self, client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        for attempt in (1, 2):
            token = await self._access_token(client)
            try:
                res = await client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
            except httpx.HTTPError as exc:
                raise GreenhouseError("Greenhouse could not be reached. Try again in a minute.") from exc
            if res.status_code == 401 and attempt == 1:
                self._token = None  # expired early: sign in again once
                continue
            if res.status_code == 403:
                raise GreenhouseError(
                    "Greenhouse refused this request. The credentials need the list permissions for jobs, "
                    "applications, candidates and attachments, authorised by a Site Admin."
                )
            if res.status_code == 429:
                raise GreenhouseError("Greenhouse is limiting requests right now. Try again in a minute.")
            if not res.is_success:
                raise GreenhouseError(f"Greenhouse returned an error (status {res.status_code}). Try again later.")
            return res
        raise GreenhouseError("Greenhouse did not accept the session. Connect Greenhouse again.")

    async def _list(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        async with self._http() as client:
            url: str | None = f"{API_BASE}{path}"
            query: dict[str, Any] | None = {"per_page": 500, **params}
            for _ in range(MAX_PAGES):
                if url is None:
                    break
                res = await self._get(client, url, query)
                data = res.json()
                out.extend(data if isinstance(data, list) else data.get("data", []) if isinstance(data, dict) else [])
                url, query = _next_url(res), None  # the cursor link carries everything
        return out

    async def check(self) -> None:
        """Raise GreenhouseError unless the credentials can list jobs."""
        async with self._http() as client:
            await self._get(client, f"{API_BASE}/v3/jobs", {"per_page": 1})

    async def open_jobs(self) -> list[dict[str, Any]]:
        jobs = await self._list("/v3/jobs", {"status": "open"})
        return sorted(
            ({"id": j["id"], "name": j.get("name") or f"Job {j['id']}", "opened_at": j.get("opened_at")} for j in jobs
             if not j.get("is_template")),
            key=lambda j: (j["name"] or "").lower(),
        )

    async def applications(self, job_id: int) -> list[dict[str, Any]]:
        return await self._list("/v3/applications", {"job_ids": str(job_id), "status": "in_process"})

    async def candidates(self, ids: list[int]) -> dict[int, dict[str, Any]]:
        out: dict[int, dict[str, Any]] = {}
        for i in range(0, len(ids), 50):
            for c in await self._list("/v3/candidates", {"ids": ",".join(str(x) for x in ids[i:i + 50])}):
                out[int(c["id"])] = c
        return out

    async def resumes(self, application_ids: list[int]) -> dict[int, dict[str, Any]]:
        """application id -> its newest resume attachment."""
        out: dict[int, dict[str, Any]] = {}
        for i in range(0, len(application_ids), 50):
            batch = ",".join(str(x) for x in application_ids[i:i + 50])
            for a in await self._list("/v3/attachments", {"application_ids": batch, "type": "resume"}):
                app_id = a.get("application_id")
                if app_id is None:
                    continue
                current = out.get(int(app_id))
                if current is None or (a.get("created_at") or "") > (current.get("created_at") or ""):
                    out[int(app_id)] = a
        return out

    async def download(self, url: str) -> bytes:
        async with self._http() as client:
            try:
                async with client.stream("GET", url) as res:
                    if not res.is_success:
                        raise GreenhouseError(f"The resume could not be downloaded (status {res.status_code}).")
                    chunks, size = [], 0
                    async for chunk in res.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_ATTACHMENT_BYTES:
                            raise GreenhouseError("The resume is larger than 10 MB.")
                        chunks.append(chunk)
                    return b"".join(chunks)
            except httpx.HTTPError as exc:
                raise GreenhouseError("The resume could not be downloaded. Try again later.") from exc


def first_value(items: Any, prefer: tuple[str, ...] = ()) -> str | None:
    """The preferred {value, type} entry's value (e.g. personal email first)."""
    if not isinstance(items, list):
        return None
    values = [i for i in items if isinstance(i, dict) and (i.get("value") or "").strip()]
    for kind in prefer:
        for item in values:
            if item.get("type") == kind:
                return item["value"].strip()
    return values[0]["value"].strip() if values else None


def person(candidate: dict[str, Any]) -> dict[str, Any]:
    """What Recruiter AI keeps from a Greenhouse candidate record."""
    first = (candidate.get("preferred_name") or candidate.get("first_name") or "").strip()
    name = " ".join(p for p in (first, (candidate.get("last_name") or "").strip()) if p) or None
    linkedin = next(
        (
            s.get("value") for s in (candidate.get("social_media_addresses") or []) + (candidate.get("website_addresses") or [])
            if isinstance(s, dict) and "linkedin.com" in (s.get("value") or "").lower()
        ),
        None,
    )
    return {
        "name": name,
        "email": first_value(candidate.get("email_addresses"), ("personal", "other", "work")),
        "phone": first_value(candidate.get("phone_numbers"), ("mobile", "home", "work", "other")),
        "title": (candidate.get("title") or "").strip() or None,
        "company": (candidate.get("company") or "").strip() or None,
        "location": first_value(candidate.get("addresses"), ("home", "work", "other")),
        "linkedin_url": linkedin,
    }


def file_fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
