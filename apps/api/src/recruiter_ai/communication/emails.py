"""The words of every email Recruiter AI sends by itself: to the people who use it,
and to the clients and interviewers they work with (D89).

Pure functions, one per email, laid out by `layout.compose`. A reminder reuses the
request it repeats, so no wording is written twice. Emails to candidates are not
here: their words are the ones a recruiter approved (domain/candidate_messages.py,
drawn by `candidate_email`). The recruiter's digest is in notifications.py.
"""

from __future__ import annotations

from recruiter_ai.communication.layout import Button, Email, Facts, Part, Prose, Small, compose, one_line
from recruiter_ai.domain.candidate_messages import first_name

NO_ACCOUNT = "No account is needed."


def _hi(name: str | None) -> str:
    return f"Hi {first_name(name)}," if (name or "").strip() else "Hi,"


def _signed(*names: str | None) -> Prose:
    return Prose("Kind regards,\n" + "\n".join(n for n in names if n))


def _facts(**rows: str | None) -> Facts:
    return Facts("\n".join(f"{label}: {one_line(value)}" for label, value in rows.items() if one_line(value)))


# ------------------------------------------------- to people who use Recruiter AI


def verify_email(*, app_url: str, token: str, name: str | None, days: int) -> Email:
    return compose(
        app_url=app_url, subject="Confirm your email for Recruiter AI", title="Confirm your email",
        preview="One step left before you can email candidates and publish job pages.",
        parts=[
            Prose(f"{_hi(name)}\n\nConfirm that this is your address. Then you can email candidates and publish job pages for your team."),
            Button("Confirm my email", f"{app_url.rstrip('/')}/verify-email/{token}"),
            Small(f"The link works for {days} days. If you didn't sign up for Recruiter AI, ignore this email."),
        ])


def reset_password(*, app_url: str, token: str, minutes: int) -> Email:
    return compose(
        app_url=app_url, subject="Reset your Recruiter AI password", title="Set a new password",
        preview=f"The link works once, for {minutes} minutes.",
        parts=[
            Prose("Someone asked to reset the password for your Recruiter AI account. If it was you, set a new one here."),
            Button("Set a new password", f"{app_url.rstrip('/')}/reset-password/{token}"),
            Small(f"The link works once, for {minutes} minutes. If it wasn't you, ignore this email. Your password stays the same."),
        ])


def interview_chosen(*, app_url: str, candidate: str, kind: str, role: str, when: str, with_whom: str, where: str | None, link: str) -> Email:
    """To the recruiter who offered the times: the candidate has picked one."""
    return compose(
        app_url=app_url, subject=f"Interview confirmed: {candidate}, {when}", title=f"{candidate} chose a time", preview=f"{when}, with {with_whom}",
        parts=[
            Prose(f"{candidate}'s {kind} for {role} is confirmed."),
            _facts(When=when, With=with_whom, Where=where),
            Button("Open in Recruiter AI", link),
            Small("To move or cancel it, open the interview there."),
        ])


def problem_report(*, app_url: str, who: str, workspace: str, page: str | None, message: str, report_id: str) -> Email:
    """To the Recruiter AI team, from "Report a problem"."""
    return compose(
        app_url=app_url, subject=f"Recruiter AI report from {workspace}", title="Problem report", preview=message,
        parts=[_facts(From=who, Page=page or "(not given)", Report=report_id), Prose(message), Small("Reply to this email to answer them directly.")])


# ----------------------------------------- to clients and hiring managers


def shortlist_request(
    *, app_url: str, company: str, asker: str, reviewer: str, role: str, link: str, days: int, subject: str,
) -> Email:
    return compose(
        app_url=app_url, company=company, subject=subject, title=f"Your view on the {role} shortlist",
        preview=f"{asker} would like a yes, a no or a question for each person.",
        parts=[
            Prose(f"{_hi(reviewer)}\n\n{asker} would like your view on the shortlist for {role}.\n\n"
                  "For each person you'll see what their resume shows. Say yes, no, or ask a question."),
            Button("See the shortlist", link),
            Small(f"The link is private to you and works for {days} days. {NO_ACCOUNT}"),
            _signed(asker, company),
        ])


def client_reply(*, app_url: str, company: str, sender: str, reviewer: str, candidate: str, role: str, earlier: str, words: str) -> Email:
    """The recruiter's own words, under what they answer."""
    return compose(
        app_url=app_url, company=company, subject=f"Re: {candidate}, {role}", preview=words,
        parts=[Prose(f"{_hi(reviewer)}\n\nAbout {candidate}, for {role}. {earlier}"), Prose(words), _signed(sender, company)])


# ---------------------------------------------------------- to interviewers


def interview_details(
    *, app_url: str, company: str, interviewer: str, candidate: str, role: str, when: str, where: str | None, link: str, booked_by: str | None,
) -> Email:
    change = f"If the time doesn't suit you, reply to this email and {booked_by} will see it. " if booked_by else ""
    return compose(
        app_url=app_url, company=company, subject=f"Interview with {candidate}: {when}", title=f"Your interview with {candidate}", preview=f"{when}, for {role}",
        parts=[
            Prose(f"{_hi(interviewer)}\n\nYou're interviewing {candidate} for {role}. The link has the details and what is worth asking."),
            _facts(When=when, Candidate=candidate, Role=role, Where=where),
            Button("Prepare for the interview", link),
            Small(f"{change}Afterwards, the same link takes your feedback. {NO_ACCOUNT}"),
            _signed(booked_by, company),
        ])


def interview_booked(*, app_url: str, company: str, candidate: str, kind: str, role: str, when: str, with_whom: str, where: str | None,
                     booked_by: str | None, link: str | None) -> Email:
    """To an interviewer who isn't sent a link to prepare with. `link`: only for someone with an account."""
    parts: list[Part] = [
        Prose(f"{candidate}'s {kind} for {role} is confirmed."), _facts(When=when, Candidate=candidate, Role=role, With=with_whom, Where=where)]
    if link:
        parts.append(Button("Open in Recruiter AI", link))
    if booked_by:
        parts.append(Small(f"If the time doesn't suit you, tell {booked_by}."))
    return compose(app_url=app_url, company=company, subject=f"Interview confirmed: {candidate}, {when}", title=f"Interview with {candidate}",
                   preview=f"{when}, for {role}", parts=parts)


def interview_changed(
    *, app_url: str, company: str, interviewer: str, candidate: str, kind: str, role: str, when: str, new_when: str | None = None, new_with: str | None = None,
    new_where: str | None = None, cancelled: bool = False,
) -> Email:
    """To an interviewer whose time no longer holds: cancelled; handed to someone else
    (`new_with`); moved to `new_when`; or moving, with the candidate still to choose."""
    what = f"{candidate}'s {kind} for {role}"
    facts = _facts(When=new_when, Candidate=candidate, Role=role, Where=new_where) if new_when else None
    if cancelled:
        word, said = "cancelled", f"{what} on {when} is cancelled. You don't need to attend."
    elif new_with:
        word, said = "moved", f"{what} on {when} will not take place at that time. It is now with {new_with}, so you don't need to attend."
    elif new_when:
        word, said = "moved", f"{what} on {when} has moved. This is the new time."
    else:
        word, said = "moving", (f"{what} on {when} will not take place at that time. {candidate} has been sent new times, "
                                "and we will email you when one is chosen.")
    return compose(app_url=app_url, company=company, subject=f"Interview {word}: {candidate}, {when}", title=f"Interview {word}", preview=said,
                   parts=[Prose(f"{_hi(interviewer)}\n\n{said}"), *([facts] if facts else [])])


def feedback_request(
    *, app_url: str, company: str, interviewer: str, candidate: str, role: str, link: str, kind: str | None = None, asker: str | None = None,
    reminder: bool = False, days: int | None = None,
) -> Email:
    """Asked by the recruiter (`asker`), or by the Twin when the interview ends (`kind`), and its one reminder."""
    if reminder:
        opening = f"A reminder: your feedback on {candidate} for {role} is still needed."
    elif asker:
        opening = f"{asker} at {company} asked for your feedback on your interview with {candidate} for {role}."
    else:
        opening = f"Your {kind} with {candidate} for {role} has finished."
    lasts = f" for {days} days" if days else ""
    return compose(
        app_url=app_url, company=company, subject=f"{'Reminder: your' if reminder else 'Your'} feedback on {candidate} ({role})",
        title=f"How was your interview with {candidate}?", preview="It takes a few minutes, and no account is needed.",
        parts=[
            Prose(f"{_hi(interviewer)}\n\n{opening}\n\nIt takes a few minutes: rate each requirement and give an overall recommendation."),
            Button("Give feedback", link),
            Small(f"The link works once{lasts}. {NO_ACCOUNT} If the interview didn't happen, reply to this email."),
            _signed(asker, company),
        ])
