import asyncio
import random
import re
from typing import Protocol

import httpx

from recruiter_ai.communication.layout import Email, one_line
from recruiter_ai.domain.candidate_messages import LINK_LABELS, SCREENING, SIGN_OFF, candidate_email, first_name, render_text
from recruiter_ai.infra.settings import Settings


def sender_name(organization: str | None) -> str | None:
    """The display name candidates see: "Acme Hiring". The address stays the
    platform's sending address (D27). Characters that could break or forge
    the From header (quotes, angle brackets, line breaks, commas) are removed."""
    clean = re.sub(r'[\r\n"<>,;\\]', " ", organization or "")
    clean = re.sub(r"\s+", " ", clean).strip()[:60]
    return f"{clean} Hiring" if clean else None


def format_from(name: str | None, from_email: str) -> str:
    """'Acme Hiring <no-reply@recruiter-ai.example>'. If FROM_EMAIL already carries a
    display name, only its address is kept."""
    match = re.search(r"<([^>]+)>", from_email)
    address = (match.group(1) if match else from_email).strip()
    return f'"{name}" <{address}>' if name else from_email


class EmailNotSent(Exception):
    """The provider definitely did not send the email (safe to retry later)."""


class EmailDeliveryUncertain(Exception):
    """The provider may or may not have sent the email.

    Never retried automatically: a recruiter must confirm the outcome.
    """


class EmailProvider(Protocol):
    async def send_screening_email(
        self, to_email: str, candidate_name: str, role_title: str, token: str, idempotency_key: str
    ) -> str | None:
        ...


def screening_words(
    candidate_name: str | None, role_title: str, organization: str | None, *, company: str | None = None, applied: bool = False
) -> tuple[str, str]:
    """(subject, message) of the screening email. It carries one question (D16).
    `applied`: they applied themselves; anyone else is told why they hear from us."""
    role = one_line(role_title)
    name = first_name(candidate_name) if candidate_name and candidate_name.strip() else "there"
    return (
        f"A question about the {role} role",
        f"Hi {name},\n\n"
        f"{'Thank you for applying for' if applied else 'We have your details and are considering you for'} the {role} role"
        f"{f' at {one_line(company)}' if company else ''}.\n\n"
        "We have one question about your experience. It should only take a few minutes.\n\n"
        f"{SIGN_OFF}\nThe {f'{one_line(organization)} ' if organization else ''}hiring team",
    )


def screening_email_text(
    candidate_name: str | None, role_title: str, organization: str | None, *, link: str, company: str | None = None, applied: bool = False
) -> tuple[str, str]:
    """(subject, the message in words, with its link)."""
    subject, body = screening_words(candidate_name, role_title, organization, company=company, applied=applied)
    return subject, render_text(body, link=link, link_label=LINK_LABELS[SCREENING])


def screening_email(
    candidate_name: str | None, role_title: str, organization: str | None, *, link: str, app_url: str, company: str | None = None, applied: bool = False
) -> Email:
    """The whole email. The recruiter approves this and the provider sends it:
    there is no second copy to drift."""
    subject, body = screening_words(candidate_name, role_title, organization, company=company, applied=applied)
    return candidate_email(kind=SCREENING, subject=subject, body=body, link=link, organization=organization, app_url=app_url)


class ResendEmailProvider:
    def __init__(self, settings: Settings):
        self.api_key = settings.resend_api_key.get_secret_value() if settings.resend_api_key else None
        self.from_email = settings.from_email
        self.app_url = settings.app_url.rstrip("/")

    async def send_screening_email(
        self, to_email: str, candidate_name: str, role_title: str, token: str, idempotency_key: str,
        from_name: str | None = None, reply_to: str | None = None, organization: str | None = None,
        company: str | None = None, applied: bool = False,
    ) -> str | None:
        """Send one screening email; returns the provider's id for it, if given.

        Returns normally only when the provider accepted the email.
        Raises EmailNotSent when it definitely did not, and
        EmailDeliveryUncertain when the outcome is unknown.
        """
        if not self.api_key:
            raise EmailNotSent("Email provider is not configured")

        email = screening_email(
            candidate_name, role_title, organization, link=f"{self.app_url}/s/{token}", app_url=self.app_url, company=company,
            applied=applied)
        return await self.send_email(
            **email._asdict(), to_email=to_email, idempotency_key=idempotency_key, from_name=from_name, reply_to=reply_to)

    async def send_email(
        self, *, to_email: str, subject: str, html: str, text: str, idempotency_key: str, reply_to: str | None = None,
        from_name: str | None = None,
    ) -> str | None:
        """Send one email. Returns only when the provider accepted it, with the
        provider's id for the email (None if it gave none).

        Raises EmailNotSent when it definitely was not sent and
        EmailDeliveryUncertain when the outcome is unknown. `html` and `text`
        come from `layout.compose`, which escapes every value."""
        if not self.api_key:
            raise EmailNotSent("Email provider is not configured")
        for attempt in range(BUSY_ATTEMPTS):
            response = await self._post(
                {
                    "from": format_from(from_name, self.from_email),
                    "to": [to_email],
                    "subject": subject,
                    "html": html,
                    "text": text,
                    **({"reply_to": reply_to} if reply_to else {}),
                },
                idempotency_key,
            )
            if not _busy(response) or attempt == BUSY_ATTEMPTS - 1:
                break
            await asyncio.sleep(_wait_for(response, attempt))

        if response.is_success:
            try:
                sent_id = response.json().get("id")
            except (ValueError, AttributeError):
                sent_id = None
            return sent_id if isinstance(sent_id, str) and sent_id else None
        if response.status_code == 409 or response.status_code >= 500:
            # 409: a request with this idempotency key is in progress or was used
            # before; 5xx: the provider failed and may have partially processed it.
            raise EmailDeliveryUncertain(f"Email provider returned HTTP {response.status_code}")
        # Other 4xx: the provider rejected the request; nothing was sent.
        raise EmailNotSent(f"Email provider rejected the request (HTTP {response.status_code})")

    async def _post(self, payload: dict, idempotency_key: str) -> httpx.Response:
        """One request. Raises only when there was no answer."""
        try:
            async with httpx.AsyncClient() as client:
                return await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                        # Provider-side duplicate suppression (24h window).
                        # Supplementary only: the database is the source of truth.
                        "Idempotency-Key": idempotency_key,
                    },
                    json=payload,
                )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            # No connection was established, so nothing reached the provider.
            raise EmailNotSent(f"Could not connect to the email provider ({type(exc).__name__})") from exc
        except httpx.HTTPError as exc:
            # The request may have reached the provider (e.g. read timeout).
            raise EmailDeliveryUncertain(f"No definite response from the email provider ({type(exc).__name__})") from exc


# The provider takes a few emails a second. Approving fifteen together sends them
# all at once, so the ones it turns away wait their turn instead of failing.
BUSY_ATTEMPTS = 7


def _busy(response: httpx.Response) -> bool:
    """Turned away for coming too fast. Certain not to be sent, and certain to be
    taken a moment later; a used-up daily or monthly quota is neither."""
    if response.status_code != 429:
        return False
    try:
        return "quota" not in str(response.json().get("name") or "")
    except (ValueError, AttributeError):
        return True


def _wait_for(response: httpx.Response, attempt: int) -> float:
    """What the provider asked for (at most 5 seconds), plus a spread that grows, so
    emails turned away together don't all come back together."""
    try:
        asked = float(response.headers.get("retry-after") or 1)
    except ValueError:
        asked = 1.0
    return min(max(asked, 0.5), 5.0) + random.uniform(0, 0.5 + attempt)
