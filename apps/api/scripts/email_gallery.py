"""Every email Recruiter AI sends, with invented people, in one page to look at.

    cd apps/api && .venv/bin/python -m scripts.email_gallery [--out DIR] [--open]

Nothing is sent and no database is needed. Each email is made by the function that
makes the real one, and is shown as a desktop app, a 320px phone, dark mode, images
and web fonts off, and plain text. `samples()` is also the inventory that
tests/test_emails.py checks, so an email missing here is an email not tested.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import webbrowser
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from recruiter_ai.communication import emails, notifications
from recruiter_ai.communication.email import screening_email
from recruiter_ai.communication.layout import PRODUCT, Email
from recruiter_ai.domain import acknowledgements, interviews
from recruiter_ai.domain import candidate_messages as cm

ROOT = Path(__file__).resolve().parents[3]
PUBLIC = ROOT / "apps/web/public/email"
APP = "https://hire.example.com"
TOKEN = "0" * 32  # a placeholder for the token in a link
COMPANY, ROLE, SENDER = "Northwind Talent", "Senior Backend Engineer", "Rina Kapoor"
WHO = {"organization": COMPANY, "role_title": ROLE, "sender": SENDER}
LONG_COMPANY = "Bartholomew, Featherstonehaugh & Associates International Executive Search (Asia Pacific)"
LONG_ROLE = "Principal Staff Software Engineer, Distributed Payments Infrastructure and Cross-Border Regulatory Reporting (Fixed Term, 18 Months)"
LONG_NAME = "Wolfeschlegelsteinhausenbergerdorff-Venkatanarasimharajuvaripeta Subramaniam"


@dataclass(frozen=True)
class Sample:
    kind: str  # the email
    case: str  # "" for the ordinary one, else what is unusual about it
    audience: str  # Recruiter AI user | Candidate | Client | Interviewer | Recruiter AI team
    email: Email

    @property
    def key(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", f"{self.audience} {self.kind} {self.case}".lower()).strip("-")


def _interview(**over):
    start = datetime(2027, 1, 12, 5, 0, tzinfo=UTC)
    return SimpleNamespace(**{
        "interview_type": "Technical", "duration_minutes": 45, "timezone": "Asia/Kolkata", "interviewer_name": "Dev Menon",
        "meeting_url": "https://meet.example.com/northwind-backend", "location": None, "confirmed_start": start,
        "proposed_slots": [{"start": (start + timedelta(days=d, hours=h)).isoformat()} for d, h in ((0, 0), (1, 4), (3, 1))]} | over)


def _candidate() -> list[Sample]:
    out: list[Sample] = []

    def add(kind: str, case: str, name: str, subject: str, body: str, fixed: str = "", link: str | None = None, company: str = COMPANY) -> None:
        out.append(Sample(name, case, "Candidate", cm.candidate_email(
            kind=kind, subject=subject, body=body, fixed_block=fixed, link=link, organization=company, app_url=APP)))

    K = cm.MessageKind
    iv, page, asha = _interview(), f"{APP}/i/{TOKEN}", {"candidate_name": "Asha Rao", **WHO}
    when = interviews.format_slot(iv.confirmed_start, iv.timezone, iv.duration_minutes)
    details = interviews.details_block(iv, "Dev Menon and Mina Farouk").replace(interviews.CHOSEN_TIME, when)

    for case, name, role, org, applied in (
            ("", "Asha Rao", ROLE, COMPANY, True), ("Missing name, long role title, added by the recruiter", None, LONG_ROLE, LONG_COMPANY, False)):
        out.append(Sample("Screening question", case, "Candidate", screening_email(name, role, org, link=f"{APP}/s/{TOKEN}", app_url=APP, applied=applied)))
    invite = f"{APP}/jobs/senior-backend-engineer?invite={TOKEN}&src=linkedin"
    add(K.APPLY_INVITATION, "", "Invitation to apply", *cm.apply_invitation_draft(**asha, source_platform="linkedin"), link=invite)
    add(K.APPLY_INVITATION, "Someone who applied before", "Invitation to apply", *cm.rediscovery_invitation_draft(**asha, company="PayNest"), link=invite)
    subject, body = acknowledgements.default_text(**WHO)
    add(K.ACKNOWLEDGEMENT, "", "Application received", subject, body.replace(acknowledgements.FIRST_NAME, acknowledgements.safe_first_name("Zoë Müller")))
    add(K.INTERVIEW_INVITATION, "", "Interview invitation", *cm.invitation_draft(**asha, interview_type="Technical", rescheduled=False),
        interviews.invitation_block(iv), page)
    add(K.INTERVIEW_INVITATION, "New times", "Interview invitation", *cm.invitation_draft(**asha, interview_type="Technical", rescheduled=True),
        interviews.invitation_block(iv, replaces=iv), page)
    office = _interview(meeting_url=None, location="Northwind House, 4th floor, 12 Residency Road, Bengaluru 560025 (ask for Rina at reception)")
    follow = cm.followup_drafts(**asha, interview_type="Technical")
    add(K.INTERVIEW_CONFIRMATION, "", "Interview confirmation", *follow[K.INTERVIEW_CONFIRMATION], details, page)
    add(K.INTERVIEW_CONFIRMATION, "At an office, no page to open", "Interview confirmation", *follow[K.INTERVIEW_CONFIRMATION],
        interviews.details_block(office).replace(interviews.CHOSEN_TIME, when))
    add(K.INTERVIEW_REMINDER, "", "Interview reminder", *follow[K.INTERVIEW_REMINDER], details, page)
    add(K.INTERVIEW_CANCELLATION, "", "Interview cancellation", *cm.cancellation_draft(**asha, when=when))
    add(K.REJECTION, "", "Not progressing", *cm.rejection_draft(**asha))
    add(K.REJECTION, "Long name and role title", "Not progressing", *cm.rejection_draft(
        candidate_name=LONG_NAME, role_title=LONG_ROLE, organization=LONG_COMPANY, sender=SENDER, applied=False), company=LONG_COMPANY)
    add(K.ROLE_CLOSED, "", "Role closed", *cm.role_closed_draft(**asha, filled=True))
    add(K.GENERAL, "", "Written by the recruiter", "Quick question about your notice period",
        f"Hi Asha,\n\nThank you for your time today. Could you tell me:\n- your notice period\n- whether you could start in March\n\n{cm.SIGN_OFF}\n{SENDER}\n{COMPANY}")
    add(K.GENERAL, "In Urdu and Hindi", "Written by the recruiter", "آپ کی درخواست · आपका आवेदन",
        f"محترمہ عائشہ،\n\nآپ کی درخواست مل گئی ہے۔ کیا آپ منگل کو بات کر سکتی ہیں؟\n\nनमस्ते आयशा, क्या आप मंगलवार को बात कर सकती हैं?\n\n{cm.SIGN_OFF}\n{SENDER}\n{COMPANY}")
    return out


def _others() -> list[Sample]:
    iv = _interview()
    when = interviews.format_slot(iv.confirmed_start, iv.timezone, iv.duration_minutes)
    later = interviews.format_slot(iv.confirmed_start + timedelta(days=2), iv.timezone, iv.duration_minutes)
    base = {"app_url": APP, "company": COMPANY}
    talk = {"candidate": "Asha Rao", "role": ROLE}
    form, shortlist = f"{APP}/f/{TOKEN}{TOKEN}", f"{APP}/r/{TOKEN}-{TOKEN}"
    goal, second = UUID(int=0x5D1F7C32A9E84B60B1C2D3E4F5061728), UUID(int=0x6D1F7C32A9E84B60B1C2D3E4F5061728)
    News = notifications.RoleNews
    needs = notifications.NEEDS_WORDS

    def digest(news: list[notifications.RoleNews], *, weekly: bool = False) -> Email:
        return notifications.compose(app_url=APP, organization_name=COMPANY, news=news, weekly=weekly)

    changed = {**base, **talk, "kind": "technical interview", "when": when}
    told = {**changed, "interviewer": "Dev Menon"}
    return [
        Sample("Verify email", "", "Recruiter AI user", emails.verify_email(app_url=APP, token=TOKEN, name="rina kapoor", days=3)),
        Sample("Verify email", "Missing name", "Recruiter AI user", emails.verify_email(app_url=APP, token=TOKEN, name=None, days=3)),
        Sample("Password reset", "", "Recruiter AI user", emails.reset_password(app_url=APP, token=TOKEN, minutes=60)),
        Sample("Interview time chosen", "", "Recruiter AI user", emails.interview_chosen(
            app_url=APP, **talk, kind="technical interview", when=when, with_whom="Dev Menon", where=iv.meeting_url, link=f"{APP}/applications/{goal}")),
        Sample("New-items digest", "", "Recruiter AI user", digest([
            News(ROLE, goal, applied=3, recommended=["Asha Rao", "Zoë Müller"], needs_you=Counter({needs["screening_approval"]: 1, needs["interview_times"]: 2})),
            News("Finance Manager", second, applied=1, needs_you=Counter({needs["client_no"]: 1}))])),
        Sample("New-items digest", "Long names, one role", "Recruiter AI user", digest([
            News(LONG_ROLE, goal, recommended=[LONG_NAME, "محمد عبد الرحمن", "Nguyễn Thị Ánh Tuyết"])])),
        Sample("Quiet role", "", "Recruiter AI user", digest([
            News(ROLE, goal, warning="No strong match in 10 days. 4 of 6 people don't show Python.")])),
        Sample("Weekly summary", "", "Recruiter AI user", digest([
            News(ROLE, goal, applied=9, recommended=["Asha Rao"], decided=4, needs_you=Counter({notifications.WAITING_ITEM: 2})),
            News("Finance Manager", second, applied=2, decided=1)], weekly=True)),
        Sample("Shortlist link", "", "Client", emails.shortlist_request(**base, asker=SENDER, reviewer="Priya Nair", role=ROLE, link=shortlist, days=30,
            subject=f"Your view on 3 people for {ROLE}, 12 Jan")),
        Sample("Shortlist link", "Long names", "Client", emails.shortlist_request(
            app_url=APP, company=LONG_COMPANY, asker=LONG_NAME, reviewer=LONG_NAME, role=LONG_ROLE, link=shortlist, days=30,
            subject=f"Your view on 1 person for {LONG_ROLE}, 12 Jan (2)")),
        Sample("Reply to a client", "", "Client", emails.client_reply(
            **base, **talk, sender=SENDER, reviewer="Priya Nair", earlier="You asked about them: “Can they start in March?”", words="Yes, from 2 March.\nShe has already told her manager.")),
        Sample("Interview details", "", "Interviewer", emails.interview_details(
            **base, **talk, interviewer="Dev Menon", when=when, where=iv.meeting_url, link=form, booked_by=SENDER)),
        Sample("Interview details", "Non-English names", "Interviewer", emails.interview_details(
            app_url=APP, company="株式会社ノースウィンド", interviewer="Łukasz Żółć", candidate="محمد عبد الرحمن", role=ROLE, when=when, where=None, link=form, booked_by="Søren Ærø")),
        Sample("Interview confirmed", "", "Interviewer", emails.interview_booked(
            **changed, with_whom="Dev Menon and Mina Farouk", where=iv.meeting_url, booked_by=SENDER, link=None)),
        Sample("Interview moved", "", "Interviewer", emails.interview_changed(**told, new_when=later, new_where=iv.meeting_url)),
        Sample("Interview moved", "New times not chosen yet", "Interviewer", emails.interview_changed(**told)),
        Sample("Interview moved", "Now with someone else", "Interviewer", emails.interview_changed(**told, new_with="Mina Farouk")),
        Sample("Interview cancelled", "", "Interviewer", emails.interview_changed(**told, cancelled=True)),
        Sample("Feedback request", "", "Interviewer", emails.feedback_request(
            **base, **talk, interviewer="Dev Menon", link=form, kind="technical interview", days=14)),
        Sample("Feedback request", "Asked by the recruiter", "Interviewer", emails.feedback_request(
            **base, **talk, interviewer="Dev Menon", link=form, asker=SENDER, days=14)),
        Sample("Feedback reminder", "", "Interviewer", emails.feedback_request(**base, **talk, interviewer="Dev Menon", link=form, reminder=True)),
        Sample("Problem report", "", "Recruiter AI team", emails.problem_report(
            app_url=APP, who=f"{SENDER} (rina@northwind.example.com) at {COMPANY}", workspace=COMPANY, page=f"/goals/{goal}",
            message="The list didn't load after I uploaded 40 resumes.\n\nI tried twice.", report_id=str(second))),
    ]


def samples() -> list[Sample]:
    return [*_others(), *_candidate()]


# ----------------------------------------------------------------- the page


def views(email: Email) -> dict[str, str]:
    """The email as each kind of app would show it."""
    local = email.html.replace(f"{APP}/email/", "email/")
    light = local.replace("(prefers-color-scheme:dark)", "not all")
    return {
        "light": light,
        "dark": local.replace("(prefers-color-scheme:dark)", "all"),
        "off": re.sub(r"@font-face\{[^}]*\}", "", re.sub(r'(<img[^>]*?) src="[^"]*"', r"\1", light)),
    }


PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Recruiter AI emails</title><style>
@font-face{font-family:Schibsted Grotesk;src:url(email/fonts/schibsted-grotesk-latin.woff2);font-weight:400 900}@font-face{font-family:IBM Plex Sans;src:url(email/fonts/ibm-plex-sans-latin.woff2);font-weight:100 700}
*{box-sizing:border-box}body{margin:0;background:#f3f5f4;color:#16201c;font:14px/22px IBM Plex Sans,Arial,sans-serif;display:grid;grid-template-columns:264px 1fr;min-height:100vh}
nav{background:#ffffff;border-right:1px solid #dbe1de;padding:24px 16px;position:sticky;top:0;height:100vh;overflow:auto}nav b{display:block;margin:18px 8px 4px;font-weight:500;color:#596660;font-size:12px}
nav a{display:block;padding:5px 8px;border-radius:4px;color:#43504a;text-decoration:none}nav a[aria-current]{background:#e5efea;color:#16201c}nav small{display:block;color:#596660;line-height:16px}
main{padding:32px;min-width:0}h1,h2{font-family:Schibsted Grotesk,Arial,sans-serif;font-weight:700;margin:0}h1{font-size:24px;line-height:30px;padding:0 8px}h2{font-size:32px;line-height:40px}.meta{color:#43504a;margin:6px 0 24px}.meta strong{font-weight:500;color:#16201c}
.row{display:flex;gap:24px;flex-wrap:wrap;align-items:flex-start}figure{margin:0 0 24px}figcaption{font-size:12px;color:#596660;margin:0 0 6px}iframe{border:1px solid #bfc9c4;border-radius:8px;display:block;background:#fff}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/20px ui-monospace,monospace;background:#fff;border:1px solid #bfc9c4;border-radius:8px;padding:16px;margin:0;width:640px;max-width:100%}
@media(max-width:800px){body{display:block}nav{position:static;height:auto}main{padding:16px}iframe{max-width:100%}}</style></head><body><nav><h1>Emails</h1><div id="list"></div></nav><main id="main"></main><script>
const S=__DATA__;const list=document.getElementById("list"),main=document.getElementById("main");let last;
const el=(t,p={},...c)=>{const e=Object.assign(document.createElement(t),p);e.append(...c);return e};
for(const s of S){if(s.audience!==last){list.append(el("b",{textContent:s.audience}));last=s.audience}list.append(el("a",{href:"#"+s.key,id:"nav-"+s.key},s.kind,...(s.case?[el("small",{textContent:s.case})]:[])))}
const frame=(title,html,w)=>{const f=el("iframe",{title,width:w});f.srcdoc=html;f.onload=()=>{const fit=()=>f.height=f.contentDocument.documentElement.scrollHeight+2;fit();f.contentDocument.fonts.ready.then(fit)};return el("figure",{},el("figcaption",{textContent:title}),f)};
function show(){const s=S.find(x=>"#"+x.key===location.hash)||S[0];document.querySelectorAll("nav a").forEach(a=>a.removeAttribute("aria-current"));document.getElementById("nav-"+s.key).setAttribute("aria-current","page");
main.replaceChildren(el("h2",{textContent:s.kind}),el("p",{className:"meta"},el("strong",{textContent:"Subject "}),s.subject,el("br"),el("strong",{textContent:"Preview text "}),s.preview,el("br"),el("strong",{textContent:"Size "}),(s.bytes/1024).toFixed(1)+" KB"),
el("div",{className:"row"},frame("Desktop",s.light,640),frame("320px",s.light,322)),el("div",{className:"row"},frame("Dark",s.dark,640),frame("Dark, 320px",s.dark,322)),el("div",{className:"row"},frame("Images and web fonts off",s.off,640),el("figure",{},el("figcaption",{textContent:"Plain text"}),el("pre",{textContent:s.text}))));scrollTo(0,0)}
addEventListener("hashchange",show);show();</script></body></html>"""


def preview_of(email: Email) -> str:
    from html import unescape

    found = re.search(r"mso-hide:all;\">(.*?)&#847;", email.html, re.S)
    return unescape(found[1]) if found else ""


def write(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PUBLIC, out / "email", dirs_exist_ok=True)
    data = []
    for s in samples():
        v = views(s.email)
        (out / f"{s.key}.html").write_text(s.email.html.replace(f"{APP}/email/", "email/"), encoding="utf-8")
        (out / f"{s.key}.txt").write_text(s.email.text, encoding="utf-8")
        data.append({"key": s.key, "kind": s.kind, "case": s.case, "audience": s.audience, "subject": s.email.subject, "preview": preview_of(s.email),
                     "bytes": len(s.email.html.encode()), "text": s.email.text, **v})
    # "</" would end the page's own script early.
    (out / "index.html").write_text(PAGE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")
    return out / "index.html"


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=f"Preview every {PRODUCT} email. Sends nothing.")
    args.add_argument("--out", type=Path, default=ROOT / "scratch/email-gallery")
    args.add_argument("--open", action="store_true", help="open it in the browser")
    opts = args.parse_args()
    index = write(opts.out.resolve())
    print(f"{len(samples())} emails: {index}")
    if opts.open:
        webbrowser.open(index.as_uri())
