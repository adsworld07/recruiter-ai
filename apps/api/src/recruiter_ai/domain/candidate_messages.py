"""Recruiter-approved candidate messages (D26): pure rules, no I/O.

The same guarantees as screening emails (T4, G-04), extended to rejection and
interview emails:

- A message is sent only from APPROVED, with a recorded approver, to the
  approved recipient, with content whose hash equals the approved hash.
  Editing the subject or body clears the approval (status back to DRAFT).
- SENDING is committed before the provider call. A definite provider answer
  gives SENT or FAILED; anything else leaves SENDING with
  `delivery_uncertain`, which is never retried automatically: a recruiter
  confirms "sent" or "not sent".
- Drafts are written from fixed templates, not by a model: no reasons are
  given to candidates, nothing is invented, and no candidate data goes to a
  model to write them.
"""

from __future__ import annotations

import hashlib
import re
import hmac
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from recruiter_ai.communication import layout
from recruiter_ai.domain.clients import OUR_CLIENT
from recruiter_ai.domain.interviews import a_spoken, spoken
from recruiter_ai.infra.settings import get_settings


class MessageKind(StrEnum):
    REJECTION = "rejection"
    INTERVIEW_INVITATION = "interview_invitation"
    INTERVIEW_CANCELLATION = "interview_cancellation"
    GENERAL = "general"  # a message the recruiter writes; same approval rules
    # D32: someone found on another site, who has not applied, is asked whether
    # they'd like to. Sent only on the recruiter's approval, like every message.
    APPLY_INVITATION = "apply_invitation"
    # B-06: approved together with the invitation; sent once the candidate has chosen a time.
    INTERVIEW_CONFIRMATION = "interview_confirmation"
    INTERVIEW_REMINDER = "interview_reminder"
    # B-08: approved by the recruiter when the job page goes live; one per application.
    ACKNOWLEDGEMENT = "acknowledgement"
    # The role closed before anyone decided on them. Not a rejection: no decision is recorded.
    ROLE_CLOSED = "role_closed"


# Sent after the invitation, never before a time is confirmed.
FOLLOWUPS = (MessageKind.INTERVIEW_CONFIRMATION.value, MessageKind.INTERVIEW_REMINDER.value)
REMIND_BEFORE = timedelta(hours=24)
# A reminder this late says nothing new, so it isn't sent.
REMINDER_GRACE = timedelta(hours=2)


class MessageStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    CANCELLED = "cancelled"


EDITABLE = {MessageStatus.DRAFT.value, MessageStatus.APPROVED.value, MessageStatus.FAILED.value}
APPROVABLE = {MessageStatus.DRAFT.value}
RETRYABLE = {MessageStatus.APPROVED.value, MessageStatus.FAILED.value}
CANCELLABLE = {MessageStatus.DRAFT.value, MessageStatus.APPROVED.value, MessageStatus.FAILED.value}
# A SENDING attempt younger than this may still be in flight (job timeout 300 s).
IN_FLIGHT_WINDOW = timedelta(minutes=10)
MAX_SUBJECT = 200
MAX_BODY = 5000


def content_hash(subject: str, body: str, fixed_block: str = "") -> str:
    """What an approval binds to: the exact subject, body and generated block."""
    joined = "\x1f".join((subject, body, fixed_block)).encode()
    return hashlib.sha256(joined).hexdigest()


def emails_match(a: str | None, b: str | None) -> bool:
    return bool(a and b) and a.strip().lower() == b.strip().lower()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def delivery_state(msg, now: datetime | None = None) -> str:
    """What the recruiter sees: draft | scheduled | queued | approved_not_sent | sending |
    unconfirmed | sent | bounced | not_sent | cancelled."""
    now = now or datetime.now(UTC)
    status = msg.status
    if status == MessageStatus.DRAFT.value:
        return "draft"
    if status == MessageStatus.APPROVED.value:
        queued = _aware(msg.queued_at)
        if queued is None and not msg.queue_failed and msg.kind in FOLLOWUPS:
            due = _aware(msg.send_at)
            if due is None or now < due + REMINDER_GRACE:
                return "scheduled"
        if not msg.queue_failed and queued is not None and now - queued <= IN_FLIGHT_WINDOW:
            return "queued"
        return "approved_not_sent"
    if status == MessageStatus.SENDING.value:
        started = _aware(msg.sending_started_at)
        if msg.delivery_uncertain or started is None or now - started > IN_FLIGHT_WINDOW:
            return "unconfirmed"
        return "sending"
    if status == MessageStatus.SENT.value:
        return "sent"
    if status == MessageStatus.FAILED.value:
        from recruiter_ai.communication.bounces import is_bounced

        return "bounced" if is_bounced(msg.error_detail) else "not_sent"
    return "cancelled"


def may_reach_candidate(msg) -> bool:
    """True once the email may have left (sent, or delivery unknown)."""
    return msg.status in (MessageStatus.SENDING.value, MessageStatus.SENT.value)


# ------------------------------------------------------------------ templates
# `company` is where the job is, when that isn't the workspace (domain/clients.py).


_INITIALS = re.compile(r"[A-Za-z]\.?|(?:[A-Za-z]\.)+[A-Za-z]?")


def _tidied(word: str) -> str:
    plain = word.replace("'", "").replace("’", "").replace("-", "")
    return word.title() if plain.isalpha() and (word.islower() or (word.isupper() and len(word) > 2)) else word


def first_name(name: str | None) -> str:
    """How a greeting writes it: a resume's "ARJUN" or "suresh" is tidied, "McDonald" and "AJ" are left alone.
    "S Balaji" is greeted in full: "Hi S" is nobody's name, and which part is theirs isn't ours to guess."""
    parts = (name or "").split()
    if not parts:
        return "there"
    return " ".join(map(_tidied, parts)) if _INITIALS.fullmatch(parts[0]) else _tidied(parts[0])


SIGN_OFF = "Kind regards,"


def _around_sign_off(body: str) -> tuple[str, str]:
    """(what comes before the generated details, the closing sign-off)."""
    before, gap, last = body.rstrip().rpartition("\n\n")
    return (before, last) if gap and last.startswith(SIGN_OFF) else (body, "")


# What each kind is called in a sentence ("Rina edited the email").
KIND_WORDS = {
    "rejection": "rejection email", "interview_invitation": "interview invitation",
    "interview_cancellation": "cancellation email", "general": "email", "apply_invitation": "invitation to apply",
    "interview_confirmation": "interview confirmation", "interview_reminder": "interview reminder",
    "acknowledgement": "acknowledgement", "role_closed": "email saying the role has closed",
}


def _at(company: str | None, organization: str) -> str:
    """" at PayNest" in a subject line. In a stranger's inbox "our client" names
    nobody, so the subject leaves it out; the email itself still says it."""
    return "" if company == OUR_CLIENT else f" at {company or organization}"


def rejection_draft(*, candidate_name: str | None, role_title: str, organization: str, sender: str, company: str | None = None, applied: bool = True) -> tuple[str, str]:
    """`applied`: they applied themselves. Someone the recruiter added is not thanked for an application."""
    subject = f"{'Your application for' if applied else 'Update on'} {role_title}{_at(company, organization)}"
    opening = (
        f"Thank you for your interest in the {role_title} role at {company or organization}, and for the time you "
        "put into your application.\n\n"
        "We've decided not to move forward with your application for this role. We know this isn't the news "
        "you were hoping for.\n\n"
        "We wish you the very best in your search.\n\n"
        if applied
        else f"We have been considering you for the {role_title} role at {company or organization}. "
        "We've decided not to move forward for this role.\n\n"
        "We wish you the very best in your search.\n\n"
    )
    body = (
        f"Hi {first_name(candidate_name)},\n\n{opening}"
        f"Kind regards,\n{sender}\n{organization}"
    )
    return subject, body


def role_closed_draft(
    *, candidate_name: str | None, role_title: str, organization: str, sender: str, company: str | None = None, filled: bool, applied: bool = True
) -> tuple[str, str]:
    """Says only that the role has closed. Why it stopped is for the team. `applied` as in `rejection_draft`."""
    where = f"{role_title} role at {company or organization}"
    ended = "The position has now been filled" if filled else "We are no longer hiring for this role"
    subject = f"Update on {role_title}{_at(company, organization)}"
    body = (
        f"Hi {first_name(candidate_name)},\n\n"
        f"{f'Thank you for your interest in the {where}' if applied else f'We have been considering you for the {where}'}.\n\n"
        f"{ended}, so we won't be taking things further this time. We're sorry not to have better news.\n\n"
        "We wish you the very best in your search.\n\n"
        f"Kind regards,\n{sender}\n{organization}"
    )
    return subject, body


def _interview_subject(what: str, role_title: str, company: str | None, organization: str, interview_type: str | None, instead_of: str | None = None) -> str:
    """Says which interview. With one subject for every round, a mail app stacks the
    second email on the first and folds its link away as text already read."""
    which = ", ".join(x for x in (interview_type, f"instead of {instead_of}" if instead_of else None) if x)
    return f"{what}: {role_title}{_at(company, organization)}{f' ({which})' if which else ''}"


def invitation_draft(
    *,
    candidate_name: str | None,
    role_title: str,
    organization: str,
    sender: str,
    company: str | None = None,
    interview_type: str,
    rescheduled: bool,
    applied: bool = True,
    asked: bool = False,
    instead_of: str | None = None,
    invited_before: bool = False,
) -> tuple[str, str]:
    subject = (
        _interview_subject("New interview times", role_title, company, organization, interview_type, instead_of)
        if rescheduled
        else _interview_subject("New interview invitation" if invited_before else "Interview invitation", role_title, company, organization, interview_type)
    )
    opening = (
        # They told us the first times didn't work: nothing of ours moved.
        "Thank you for letting us know those times don't work. Here are some others; please choose one below."
        if rescheduled and asked
        else "We need to change the time of your interview, and we're sorry for the inconvenience. "
        "Please choose a new time below."
        if rescheduled
        else f"Thank you for applying for the {role_title} role. We'd like to invite you to {a_spoken(interview_type)}."
        if applied
        else f"We'd like to invite you to {a_spoken(interview_type)} for the {role_title} role at {company or organization}."
    )
    body = f"Hi {first_name(candidate_name)},\n\n{opening}\n\nKind regards,\n{sender}\n{organization}"
    return subject, body


def followup_drafts(
    *, candidate_name: str | None, role_title: str, organization: str, sender: str, company: str | None = None, interview_type: str
) -> dict[str, tuple[str, str]]:
    """{kind: (subject, body)} for the confirmation and the reminder (B-06)."""
    kind = spoken(interview_type)
    hello, bye = f"Hi {first_name(candidate_name)},", f"Kind regards,\n{sender}\n{organization}"
    cannot = "If you can no longer make it, reply to this email and we'll find another time."
    return {
        MessageKind.INTERVIEW_CONFIRMATION.value: (
            _interview_subject("Interview confirmed", role_title, company, organization, interview_type),
            f"{hello}\n\nThank you. Your {kind} for the {role_title} role is confirmed. The details are below.\n\n{cannot}\n\n{bye}",
        ),
        MessageKind.INTERVIEW_REMINDER.value: (
            _interview_subject("Interview reminder", role_title, company, organization, interview_type),
            f"{hello}\n\nThis is a reminder of your {kind} for the {role_title} role. The details are below.\n\n{cannot}\n\n{bye}",
        ),
    }


def cancellation_draft(
    *, candidate_name: str | None, role_title: str, organization: str, sender: str, company: str | None = None, when: str | None,
    standing: str | None = None, interview_type: str | None = None,
) -> tuple[str, str]:
    """The note when an interview the candidate knew about is cancelled. What it
    says next depends on where they stand: someone with an offer must
    not read \"we'll be in touch about next steps\" as the offer being in doubt,
    and someone whose process ended hears that separately."""
    subject = _interview_subject("Interview cancelled", role_title, company, organization, interview_type)
    when_part = f" on {when}" if when else ""
    if standing in ("offer_accepted", "hired"):
        middle = (f"As you've accepted the offer, your interview for the {role_title} role{when_part} is no longer needed, "
                  "so we've cancelled it. Nothing else changes.")
    elif standing == "offer_made":
        middle = (f"As we've made you an offer, your interview for the {role_title} role{when_part} is no longer needed, "
                  "so we've cancelled it. The offer still stands.")
    elif standing == "withdrew":
        middle = f"As you've withdrawn, we've cancelled your interview for the {role_title} role{when_part}. Thank you for letting us know."
    elif standing in ("reject", "offer_declined"):
        middle = f"We've cancelled your interview for the {role_title} role{when_part}. We're sorry for the inconvenience."
    else:
        middle = (f"We need to cancel your interview for the {role_title} role{when_part}. "
                  "We're sorry for the inconvenience. We'll be in touch about next steps. "
                  "If you have a question, reply to this email.")
    body = f"Hi {first_name(candidate_name)},\n\n{middle}\n\nKind regards,\n{sender}\n{organization}"
    return subject, body


def general_draft(
    *, candidate_name: str | None, role_title: str, organization: str, sender: str, company: str | None = None, applied: bool = True
) -> tuple[str, str]:
    subject = f"{'Your application for ' if applied else ''}{role_title}{_at(company, organization)}"
    body = f"Hi {first_name(candidate_name)},\n\n\n\nKind regards,\n{sender}\n{organization}"
    return subject, body


PLATFORM_LABELS = {"linkedin": "LinkedIn", "naukri": "Naukri", "github": "GitHub"}


def platform_label(source_platform: str | None) -> str:
    return PLATFORM_LABELS.get((source_platform or "").lower(), "a professional network")


def apply_invitation_draft(
    *, candidate_name: str | None, role_title: str, organization: str, sender: str, company: str | None = None, source_platform: str | None
) -> tuple[str, str, str]:
    """(subject, body, fixed_block). The body is editable; the fixed block is
    not: it tells the person why they are getting this email (DPDP notice of
    where their details came from) and how to make it stop."""
    where = platform_label(source_platform)
    subject = f"{role_title}{_at(company, organization)}: would you be interested?"
    body = (
        f"Hi {first_name(candidate_name)},\n\n"
        f"I'm {sender}, and I'm hiring for the {role_title} role at {company or organization}. I came across your "
        f"profile on {where}, and your background looks relevant to what we're looking for.\n\n"
        "If you're interested, you can read about the role and apply using the link below. It takes a few "
        "minutes, and you'll be asked for your resume.\n\n"
        "If it isn't for you, there's no need to reply.\n\n"
        f"Kind regards,\n{sender}\n{organization}"
    )
    fixed_block = (
        f"Why you're receiving this: {organization} saw your profile on {where}. "
        f"If you don't apply, {organization} won't contact you about this role again."
    )
    return subject, body, fixed_block


def rediscovery_invitation_draft(
    *, candidate_name: str | None, role_title: str, organization: str, sender: str, company: str | None = None
) -> tuple[str, str, str]:
    """(subject, body, fixed_block) for someone who applied to this workspace
    before and was added to a new search (D19 as amended by D35). They can apply
    with the resume they already sent, or upload a newer one."""
    subject = f"{role_title}{_at(company, organization)}: would you be interested?"
    body = (
        f"Hi {first_name(candidate_name)},\n\n"
        f"I'm {sender} at {organization}. You applied to a role with us before, and we're now hiring for "
        f"the {role_title} role{f' at {company}' if company else ''}. Your background looks relevant to what we're looking for.\n\n"
        "If you're interested, you can read about the role and apply using the link below. You can apply "
        "with the resume you sent us before, or upload a newer one.\n\n"
        "If it isn't for you, there's no need to reply.\n\n"
        f"Kind regards,\n{sender}\n{organization}"
    )
    fixed_block = (
        f"Why you're receiving this: you applied to {organization} before, and they kept your details. "
        f"If you don't apply, {organization} won't contact you about this role again."
    )
    return subject, body, fixed_block


def email_parts(body: str, fixed_block: str = "", link: str | None = None, link_label: str = "") -> list[layout.Part]:
    """The message, the details Recruiter AI adds, the link, then the sign-off."""
    before, sign_off = _around_sign_off(body)
    parts: list[layout.Part] = [layout.Prose(before)]
    if fixed_block:
        parts.append(layout.Facts(fixed_block))
    if link:
        parts.append(layout.Button(link_label, link))
    if sign_off:
        parts.append(layout.Prose(sign_off))
    return parts


def render_text(body: str, fixed_block: str = "", link: str | None = None, link_label: str = "") -> str:
    """The message in words alone (also what is offered for WhatsApp, B-19)."""
    return layout.parts_text(email_parts(body, fixed_block, link, link_label))


SCREENING = "screening"  # not a stored message: its words are made when it is approved (communication/email.py)
# On the button under each kind of email that has one.
LINK_LABELS = {
    SCREENING: "Answer the question",  # one, always (D16)
    MessageKind.INTERVIEW_INVITATION.value: "Choose a time",
    MessageKind.APPLY_INVITATION.value: "View the role and apply",
    MessageKind.INTERVIEW_CONFIRMATION.value: "See your interview and add it to your calendar",
    MessageKind.INTERVIEW_REMINDER.value: "See your interview and add it to your calendar",
}


def preview_words(body: str, fixed_block: str = "") -> str:
    """What an inbox shows beside the subject: the chosen time, or the first thing
    the message says after its greeting. Always words the recruiter approved."""
    chosen = next((x.removeprefix("When: ") for x in fixed_block.split("\n") if x.startswith("When: ")), None)
    if chosen:
        return chosen
    said = [p for p in body.split("\n\n") if p.strip()]
    return said[1] if len(said) > 1 else (said[0] if said else "")


def candidate_email(
    *, kind: str, subject: str, body: str, fixed_block: str = "", link: str | None = None, organization: str | None, app_url: str
) -> layout.Email:
    """The whole email as a candidate gets it. The approval screen and the sender
    both call this, so what is approved is what is sent (D89). Everything in it is
    the approved subject, body and block, the workspace's name and our footer."""
    return layout.compose(
        app_url=app_url, company=organization or "The hiring team", subject=subject,
        # A message the recruiter writes reads as a letter, so its subject isn't repeated as a heading.
        title=None if kind == MessageKind.GENERAL.value else layout.one_line(subject),
        preview=preview_words(body, fixed_block), parts=email_parts(body, fixed_block, link, LINK_LABELS.get(kind, "Open the link")),
    )


# ------------------------------------------------------------ candidate links

_INTERVIEW_CONTEXT = b"recruiter-ai:interview-link:v1:"
_APPLY_CONTEXT = b"recruiter-ai:apply-link:v1:"


def derive_interview_token(message_id: UUID) -> str:
    """Same scheme as screening links (G-30): derived, never stored."""
    key = get_settings().secret_key.get_secret_value().encode()
    return hmac.new(key, _INTERVIEW_CONTEXT + str(message_id).encode(), hashlib.sha256).hexdigest()[:32]


def derive_apply_token(message_id: UUID) -> str:
    """D32: the apply link in an invitation. Derived, never stored; only its hash is."""
    key = get_settings().secret_key.get_secret_value().encode()
    return hmac.new(key, _APPLY_CONTEXT + str(message_id).encode(), hashlib.sha256).hexdigest()[:32]


def hash_link_token(token: str) -> str:
    return hashlib.sha256(token.strip().lower().encode()).hexdigest()
