"""Every email Recruiter AI sends, in one layout.

`scripts/email_gallery.samples()` is the inventory: each entry is made by the function
that makes the real email. tests/test_emails_sent.py checks that what a recruiter
approves is what is sent.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from scripts.email_gallery import APP, LONG_COMPANY, PUBLIC, samples, views, write
from recruiter_ai.communication import emails, layout
from recruiter_ai.communication.layout import Button, Facts, Prose, Small, compose
from recruiter_ai.domain import candidate_messages as cm

SRC = Path(layout.__file__).resolve().parents[1]
ALL = samples()
every = pytest.mark.parametrize("sample", ALL, ids=lambda s: s.key)


@pytest.fixture(autouse=True)
def clean_db():
    """Nothing here touches the database, so there is nothing to empty after each test."""


class Page(HTMLParser):
    """What someone reads and can press."""

    HIDDEN = {"style", "title", "head", "script"}

    def __init__(self, html: str) -> None:
        super().__init__()
        self.words: list[str] = []
        self.links: list[str] = []
        self.images: list[dict] = []
        self.tags: set[str] = set()
        self._off: list[str] = []
        self.feed(re.sub(r"<!--.*?-->", "", html, flags=re.S))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.add(tag)
        if tag in self.HIDDEN or (tag == "div" and "display:none" in (a.get("style") or "")):
            self._off.append(tag)
        if tag == "a":
            self.links.append(a["href"])
        if tag == "img":
            self.images.append(a)

    def handle_endtag(self, tag):
        if self._off and self._off[-1] == tag:
            self._off.pop()

    def handle_data(self, data):
        if not self._off and data.strip():
            self.words.append(data.strip())

    @property
    def text(self) -> str:
        return " ".join(self.words)


def words(s: str) -> set[str]:
    return {w.strip(".,:;•-") for w in s.split()} - {""}


# ------------------------------------------------------------- every email


def test_the_inventory_covers_every_email_the_code_can_send() -> None:
    kinds = {s.kind for s in ALL}
    assert kinds == {
        "Verify email", "Password reset", "Interview time chosen", "New-items digest", "Quiet role", "Weekly summary",
        "Screening question", "Invitation to apply", "Application received", "Interview invitation", "Interview confirmation",
        "Interview reminder", "Interview cancellation", "Not progressing", "Role closed", "Written by the recruiter",
        "Shortlist link", "Reply to a client",
        "Interview details", "Interview confirmed", "Interview moved", "Interview cancelled", "Feedback request", "Feedback reminder",
        "Problem report",
    }
    # Every composer is used by the inventory, and nothing outside the layout builds an email's HTML.
    gallery = (SRC.parents[1] / "scripts/email_gallery.py").read_text()
    made = [n for n in re.findall(r"^def ([a-z]\w+)\(", (SRC / "communication/emails.py").read_text(), re.M)]
    assert made and all(f"emails.{n}(" in gallery for n in made)
    assert {k.value for k in cm.MessageKind} == set(re.findall(r'= "(\w+)"', (SRC / "domain/candidate_messages.py").read_text().split("class MessageKind")[1].split("\n\n\n")[0]))
    assert all(f"K.{k.name}" in gallery for k in cm.MessageKind)
    builders = [p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if re.search(r"<(p|a href|table|h1|br)\b", p.read_text())]
    assert [b for b in builders if b.startswith(("communication/", "http/routes/", "domain/"))] == ["communication/layout.py"]


@every
def test_it_reads_the_same_in_html_and_in_plain_text(sample) -> None:
    page, text = Page(sample.email.html), sample.email.text
    assert "<" not in re.sub(r"<[^\s>]+@[^\s>]+>", "", text)
    said = words(text) | words(sample.email.subject)
    assert words(page.text) - said - {"Or", "open", "this", "link"} == set()
    seen = words(page.text) | words(sample.email.subject) | {w for i in page.images for w in words(i.get("alt") or "")} | set(page.links)
    assert words(text) - seen - {"Open"} == set()


@every
def test_the_header_and_footer_say_who_is_writing(sample) -> None:
    page, text = Page(sample.email.html), sample.email.text
    ours = sample.audience in ("Recruiter AI user", "Recruiter AI team")
    logos = [i for i in page.images if i["src"].endswith(("/recruiter-ai.png", "/recruiter-ai-night.png"))]
    if ours:
        assert logos and all(i["alt"] == "Recruiter AI" for i in logos)
        assert text.startswith("Recruiter AI\n\n") and text.endswith("Sent by Recruiter AI\n") and "Powered by" not in page.text
    else:
        # The recruiter's company comes first; we are the last, small line, once.
        assert not logos and page.words[0] == text.split("\n")[0] and page.words[0] != "Recruiter AI"
        assert text.endswith("\n\nPowered by Recruiter AI\n") and text.count("Recruiter AI") == page.text.count("Recruiter AI")
        [mark] = page.images
        assert mark["alt"] == "" and page.words[-1] == "Powered by Recruiter AI"
        assert text.count("Recruiter AI") <= (2 if sample.kind == "Interview confirmed" else 1)


@every
def test_it_is_safe_for_email_apps(sample) -> None:
    html, page = sample.email.html, Page(sample.email.html)
    assert len(html.encode()) < 100_000 and html.startswith("<!DOCTYPE html>")
    assert not page.tags & {"script", "svg", "form", "input", "button", "iframe", "video", "link", "object"}
    assert "max-width:600px" in html and "prefers-color-scheme:dark" in html
    assert "'Schibsted Grotesk',Arial" in html and "'IBM Plex Sans',Arial" in html
    for img in page.images:
        assert img["src"].startswith(f"{APP}/email/") and img["src"].endswith(".png") and img["width"] and img["height"] and "alt" in img
        assert (PUBLIC / img["src"].rsplit("/", 1)[1]).is_file()
    # The same few files for everyone, with nothing added: opening an email tells us nothing.
    assert {u for u in re.findall(rf"{re.escape(APP)}/email/[^\"')]+", html)} <= {
        f"{APP}/email/{f}" for f in ("recruiter-ai.png", "recruiter-ai-night.png", "recruiter-ai-mark.png", "fonts/schibsted-grotesk-latin.woff2",
                                     "fonts/schibsted-grotesk-latin-ext.woff2", "fonts/ibm-plex-sans-latin.woff2", "fonts/ibm-plex-sans-latin-ext.woff2")}
    assert all((PUBLIC / f).is_file() for f in re.findall(rf"{re.escape(APP)}/email/(fonts/[^)]+)\)", html))


@every
def test_its_links_are_plain_and_also_written_out(sample) -> None:
    page, text = Page(sample.email.html), sample.email.text
    for link in page.links:
        assert re.fullmatch(r"https://[^\s\"<>]+", link) and link in text
        assert "utm_" not in link and "click" not in link
    buttons = re.findall(r'<a href="([^"]+)" class="e-btn-t', sample.email.html)
    assert len(buttons) <= 1  # one next step
    for b in buttons:
        assert page.links.count(b.replace("&amp;", "&")) >= 2 and b.replace("&amp;", "&") in page.text


@every
def test_its_subject_and_inbox_line_are_clear(sample) -> None:
    subject, html = sample.email.subject, sample.email.html
    assert subject.strip() == subject and "\n" not in subject and 5 < len(subject) <= 400
    hidden = re.search(r"mso-hide:all;\">(.*?)&#847;", html, re.S)[1]
    assert 5 < len(hidden) and hidden != subject and len(hidden) <= 200
    if not sample.case:
        assert len(subject) <= 90


@every
def test_no_email_shows_what_is_ours_alone(sample) -> None:
    if sample.audience == "Recruiter AI user":
        return
    text = sample.email.text
    assert not re.search(r"\bNone\b|\bnull\b|[{}]|\[the ", text)
    ours = ["score", "lane", "eligib", "ai ", "algorithm", "strong match", "evidence", "must-have", "twin"]
    if sample.audience != "Interviewer":  # who is asked whether they'd recommend someone
        ours.append("recommend")
    assert [w for w in ours if w in text.lower()] == []


def test_an_interview_email_says_when_where_how_long_and_how_to_change_it() -> None:
    for s in ALL:
        if s.audience != "Candidate" or not s.kind.startswith("Interview") or s.kind == "Interview cancellation":
            continue
        t = s.email.text
        assert "IST (Asia/Kolkata)" in t and "Length: 45 minutes" in t and "Where: " in t and "What: Technical interview" in t, s.key
        assert re.search(r"none of these work|can't make|cannot make|reply to this email", t), s.key


def test_not_progressing_is_kind_brief_and_promises_nothing() -> None:
    for s in (s for s in ALL if s.kind == "Not progressing"):
        body = s.email.text
        assert "We wish you the very best" in body and "decided not to move forward" in body
        for no in ("future", "keep your", "on file", "unfortunately", "other candidates", "because", "skills", "qualif", "careful consideration"):
            assert no not in body.lower()
        assert len(body.split()) < 110


# -------------------------------------------------------------- the design


def _lum(hexed: str) -> float:
    c = [int(hexed[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_colours_are_the_design_systems_and_readable() -> None:
    css = (SRC.parents[2] / "web/src/app/globals.css").read_text()
    token = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", css))
    light = ("GROUND", "PANEL", "TEXT", "TEXT_2", "TEXT_3", "RULE", "ACTION", "ON_ACTION")
    assert {n: getattr(layout, n) for n in light} == {n: token[n.lower().replace("_", "-")] for n in light}
    for words in (layout.TEXT, layout.TEXT_2, layout.TEXT_3):
        assert contrast(words, layout.PANEL) >= 4.5 and contrast(words, layout.GROUND) >= 4.5
    for words in (layout.DARK_TEXT, layout.DARK_TEXT_2):
        assert contrast(words, layout.DARK_PANEL) >= 4.5 and contrast(words, layout.DARK_GROUND) >= 4.5
    assert contrast(layout.ON_ACTION, layout.ACTION) >= 4.5 and contrast(layout.DARK_ON_ACTION, layout.DARK_ACTION) >= 4.5
    used = set(re.findall(r"#[0-9a-f]{6}\b", "".join(s.email.html for s in ALL)))
    assert used <= {getattr(layout, n) for n in light} | {v for n, v in vars(layout).items() if n.startswith("DARK_")}


def test_the_gallery_shows_every_email_five_ways(tmp_path) -> None:
    index = write(tmp_path)
    page = index.read_text()
    assert all(s.key in page for s in ALL) and len({s.key for s in ALL}) == len(ALL)
    v = views(ALL[0].email)
    assert "prefers-color-scheme" not in v["light"] + v["dark"] and 'src="' not in v["off"] and "@font-face" not in v["off"]
    assert (tmp_path / "email/recruiter-ai.png").is_file()


# --------------------------------------------------------------- escaping

NASTY = '<img src=x onerror=alert(1)> "A" & \'B\''


def test_every_value_is_escaped_wherever_it_lands() -> None:
    bad = {"app_url": APP, "company": NASTY, "candidate": NASTY, "role": NASTY}
    made = [
        emails.interview_chosen(app_url=APP, candidate=NASTY, role=NASTY, kind=NASTY, when=NASTY, with_whom=NASTY, where=NASTY, link=f"{APP}/a"),
        emails.problem_report(app_url=APP, who=NASTY, workspace=NASTY, page=NASTY, message=NASTY, report_id="1"),
        emails.shortlist_request(app_url=APP, company=NASTY, asker=NASTY, reviewer=NASTY, role=NASTY, link=f"{APP}/r/1", days=30, subject=NASTY),
        emails.interview_changed(**bad, interviewer=NASTY, kind=NASTY, when=NASTY, new_when=NASTY, new_where=NASTY),
        emails.client_reply(**bad, sender=NASTY, reviewer=NASTY, earlier=NASTY, words=NASTY),
        emails.interview_details(**bad, interviewer=NASTY, when=NASTY, where=NASTY, link=f"{APP}/f/1", booked_by=NASTY),
        emails.feedback_request(**bad, interviewer=NASTY, link=f"{APP}/f/1", asker=NASTY, days=14),
        *(cm.candidate_email(kind=k.value, subject=NASTY, body=f"Hi {NASTY},\n\n{NASTY}", fixed_block=f"When: {NASTY}\n  • {NASTY}\n{NASTY}",
                             link=f"{APP}/i/1", organization=NASTY, app_url=APP) for k in cm.MessageKind),
    ]
    for email in made:
        page = Page(email.html)
        assert "&lt;img src=x" in email.html and "<img src=x" not in email.html
        assert all(i["src"].startswith(f"{APP}/email/") and "onerror" not in i for i in page.images)
        assert "<img src=x onerror=alert(1)>" in page.text  # they read what was typed
    named = emails.verify_email(app_url=APP, token="t", name="<b>rina</b>", days=3)
    assert "<b" not in named.html.lower().replace("<body", "").replace("<br", "") and "&lt;" in named.html


def test_only_web_addresses_can_be_pressed() -> None:
    parts = [Prose("x"), Facts("Where: javascript:alert(1)"), Button("Go", "javascript:alert(1)"), Small('see https://a.example/b"onmouseover=x.')]
    page = Page(compose(app_url=APP, subject="Subject", preview="p", parts=parts).html)
    assert page.links == ["https://a.example/b"]
    assert Page(compose(app_url=APP, subject="Subject", preview="p", parts=[Facts("Where: https://meet.example.com/a?b=1&c=2")]).html).links == [
        "https://meet.example.com/a?b=1&c=2"]


def test_a_missing_name_or_company_still_reads_well() -> None:
    e = cm.candidate_email(kind="general", subject="Hello", body="Hi there,\n\nThanks.", organization=None, app_url=APP + "/")
    assert e.text.startswith("The hiring team\n\nHi there,") and "None" not in e.html and f"{APP}//email" not in e.html
    long = next(s for s in ALL if s.kind == "Not progressing" and s.case)
    assert Page(long.email.html).words[0] == LONG_COMPANY
