"""The one layout every Recruiter AI email uses (D89; docs/DESIGN_SYSTEM.md, "Email").

An email is a list of parts: `Prose`, `Facts`, `Items`, `Button`, `Small`. Each
part holds its words once, as plain text. The text version is those words; the
HTML version is a drawing of the same words, so the two can't drift.

- To someone who uses Recruiter AI, the header is our logo. To a candidate, client
  or interviewer (`company` given) it is the recruiter's company, and we appear
  only as "Powered by Recruiter AI" in the footer.
- Email apps are not browsers: tables, inline styles, no scripts, no SVG. The
  `<style>` block only adds what an app may ignore (web fonts, dark mode).
- Nothing here is per person: the images and fonts have the same address in every
  email, so opening one tells us nothing (no tracking).
- Every value is escaped here (G-26). Callers pass plain text, never HTML.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from typing import NamedTuple

PRODUCT = "Recruiter AI"
POWERED_BY = f"Powered by {PRODUCT}"
# What a preview shows where each person's own link will be.
PRIVATE_LINK = "[their private link]"

# docs/DESIGN_SYSTEM.md, "Shared values". tests/test_emails.py compares these with globals.css.
PAPER, INK, INK_2, INK_3, LINE = "#fafaf9", "#0f0e0d", "#33312c", "#706d66", "#e2e0dc"
NIGHT, ON_NIGHT, ON_NIGHT_2 = "#0f0e0d", "#fafaf9", "#a8a49d"
ON_NIGHT_LINE = "#353433"  # --on-night-line (16% paper) on night: Outlook has no transparency

SERIF = "Newsreader,Georgia,'Times New Roman',serif"
SANS = "Geist,Arial,Helvetica,sans-serif"
WIDTH = 600


class Email(NamedTuple):
    subject: str
    html: str
    text: str


@dataclass(frozen=True)
class Prose:
    """Paragraphs, exactly as written; a blank line separates them."""

    text: str


@dataclass(frozen=True)
class Facts:
    """The details of something. "When: …" lines are drawn as a table, "  • …" lines
    as a list, anything else as a paragraph."""

    text: str


@dataclass(frozen=True)
class Item:
    title: str
    url: str
    lines: Sequence[str]


@dataclass(frozen=True)
class Items:
    """Things to look at, each with its own link (a role in the digest)."""

    items: Sequence[Item]


@dataclass(frozen=True)
class Button:
    """The one next step. Its address is also written out, for apps that hide buttons."""

    label: str
    url: str


@dataclass(frozen=True)
class Small:
    """Good to know, and quieter than the message. A link in it can be opened."""

    text: str


Part = Prose | Facts | Items | Button | Small


def one_line(value: str | None) -> str:
    return " ".join((value or "").split())


# ------------------------------------------------------------------- text


def _part_text(part: Part) -> str:
    if isinstance(part, Button):
        return f"{part.label}: {part.url}"
    if isinstance(part, Items):
        return "\n\n".join("\n".join([i.title, *(f"  - {x}" for x in i.lines), f"  Open: {i.url}"]) for i in part.items)
    return part.text


def parts_text(parts: Sequence[Part]) -> str:
    return "\n\n".join(_part_text(p) for p in parts)


# ------------------------------------------------------------------- html

_WEB_LINK = re.compile(r"https?://[^\s<>\"]+")
_FACT = re.compile(r"(When|What|Length|With|Where|Candidate|Role|From|Page|Report): (.+)")
_WRAP = "overflow-wrap:anywhere;word-break:break-word;"


def _style(size: int, line: int, color: str, *, family: str = SANS, more: str = "") -> str:
    return f"margin:0;font-family:{family};font-size:{size}px;line-height:{line}px;color:{color};{_WRAP}{more}"


def _lines(text: str) -> str:
    return escape(text).replace("\n", "<br>")


def _anchor(url: str, inner: str, css: str, style: str) -> str:
    """A link, or plain words when this isn't a web address (a preview's placeholder,
    or something typed that must never be opened, such as "javascript:")."""
    if not _WEB_LINK.fullmatch(url):
        return f'<span class="{css}" style="{style}">{inner}</span>'
    return f'<a href="{escape(url, quote=True)}" class="{css}" style="{style}" target="_blank">{inner}</a>'


def _text_link(url: str, inner: str, *, ink: str = INK) -> str:
    css = "e-ink3" if ink == INK_3 else "e-ink"
    return _anchor(url, inner, css, f"color:{ink};text-decoration:underline;{_WRAP}")


def _paragraph(text: str) -> str:
    # dir="auto": a message written in Urdu or Arabic reads from the right.
    return f'<p dir="auto" class="e-ink2 sans" style="{_style(16, 26, INK_2, more="padding:0 0 16px;")}">{_lines(text)}</p>'


def _prose(text: str) -> str:
    return "".join(_paragraph(p.strip("\n")) for p in text.split("\n\n") if p.strip())


def _row(label: str, value: str) -> str:
    shown = _text_link(value, escape(value)) if _WEB_LINK.fullmatch(value) else escape(value)
    cell = f"border-top:1px solid {LINE};padding:11px 0;vertical-align:top;"
    return (
        f'<tr><td class="e-ink3 e-line sans" width="84" style="{_style(14, 22, INK_3)}{cell}">{escape(label)}</td>'
        f'<td dir="auto" class="e-ink e-line sans" style="{_style(16, 22, INK)}{cell}">{shown}</td></tr>'
    )


def _facts(text: str) -> str:
    out: list[str] = []
    rows: list[str] = []
    bullets: list[str] = []

    def flush() -> None:
        if rows:
            out.append(
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="e-line" '
                f'style="table-layout:fixed;border-bottom:1px solid {LINE};margin:4px 0 20px;">{"".join(rows)}</table>'
            )
        if bullets:
            out.append(
                f'<ul class="e-ink sans" style="{_style(16, 24, INK, more="padding:0 0 16px 20px;")}">'
                + "".join(f'<li style="padding:0 0 6px;">{b}</li>' for b in bullets) + "</ul>"
            )
        rows.clear()
        bullets.clear()

    for line in text.split("\n"):
        if fact := _FACT.fullmatch(line.strip()):
            if bullets:
                flush()
            rows.append(_row(fact[1], fact[2]))
        elif line.strip().startswith("• "):
            if rows:
                flush()
            bullets.append(escape(line.strip()[2:]))
        elif line.strip():
            flush()
            out.append(_paragraph(line.strip()))
    flush()
    return "".join(out)


def _items(items: Sequence[Item]) -> str:
    return "".join(
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="table-layout:fixed;">'
        f'<tr><td class="e-line" style="border-top:1px solid {LINE};padding:16px 0;">'
        f'<p dir="auto" class="sans" style="{_style(16, 24, INK, more="font-weight:500;")}">{_text_link(i.url, escape(i.title))}</p>'
        + "".join(f'<p dir="auto" class="e-ink2 sans" style="{_style(15, 23, INK_2, more="padding:4px 0 0;")}">{escape(x)}</p>' for x in i.lines)
        + "</td></tr></table>"
        for i in items
    )


def _button(b: Button) -> str:
    # The colour is on the cell, so Outlook (which ignores padding on links) still draws a button.
    label = _anchor(
        b.url, escape(b.label), "e-btn-t sans",
        f"display:inline-block;padding:13px 24px;font-family:{SANS};font-size:16px;line-height:22px;font-weight:500;"
        f"color:{PAPER};text-decoration:none;border-radius:4px;",
    )
    small = _style(13, 20, INK_3, more="padding:12px 0 20px;")
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 0;"><tr>'
        f'<td class="e-btn" bgcolor="{INK}" style="background-color:{INK};border-radius:4px;mso-padding-alt:13px 24px;">{label}</td>'
        "</tr></table>"
        f'<p class="e-ink3 sans" style="{small}">Or open this link: {_text_link(b.url, escape(b.url), ink=INK_3)}</p>'
    )


def _small(text: str, *, ink: str = INK_3) -> str:
    parts, at = [], 0
    for m in _WEB_LINK.finditer(text):
        url = m[0].rstrip(".,;:)")
        parts += [_lines(text[at:m.start()]), _text_link(url, escape(url), ink=ink)]
        at = m.start() + len(url)
    parts.append(_lines(text[at:]))
    return f'<p class="e-ink3 sans" style="{_style(14, 22, ink, more="padding:0 0 16px;")}">{"".join(parts)}</p>'


def _part_html(part: Part) -> str:
    match part:
        case Prose(text):
            return _prose(text)
        case Facts(text):
            return _facts(text)
        case Items(items):
            return _items(items)
        case Button():
            return _button(part)
        case Small(text):
            return _small(text)


def _head(subject: str, assets: str) -> str:
    def face(family: str, file: str, weight: str, only: str = "") -> str:
        return (f"@font-face{{font-family:{family};font-style:normal;font-weight:{weight};"
                f"src:url({assets}/fonts/{file}.woff2) format('woff2');{only}}}")

    return (
        '<!DOCTYPE html><html lang="en" xmlns:o="urn:schemas-microsoft-com:office:office"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="x-apple-disable-message-reformatting">'
        '<meta name="format-detection" content="telephone=no,date=no,address=no,email=no,url=no">'
        '<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">'
        f"<title>{escape(subject)}</title>"
        # Outlook on Windows shows Times when it doesn't know the first font, so it is told which to use.
        "<!--[if mso]><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml>"
        "<style>.sans{font-family:Arial,sans-serif!important}.serif{font-family:Georgia,serif!important}</style><![endif]-->"
        "<!--[if !mso]><!--><style>"
        + face("Newsreader", "newsreader-latin", "200 800")
        + face("Newsreader", "newsreader-latin-ext", "200 800", "unicode-range:U+100-130,U+132-151,U+154-2BA,U+1E00-1E9F,U+1EF2-1EFF")
        + face("Geist", "geist-latin", "100 900")
        + "</style><!--<![endif]-->"
        "<style>:root{color-scheme:light dark;supported-color-schemes:light dark}"
        "body{margin:0;padding:0;-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}"
        "@media (max-width:480px){.e-pad{padding-left:20px!important;padding-right:20px!important}.e-title{font-size:24px!important;line-height:30px!important}}"
        "@media (prefers-color-scheme:dark){"
        f".e-bg{{background-color:{NIGHT}!important}}.e-ink,.e-ink2{{color:{ON_NIGHT}!important}}.e-ink3{{color:{ON_NIGHT_2}!important}}"
        f".e-line{{border-color:{ON_NIGHT_LINE}!important}}.e-btn{{background-color:{PAPER}!important}}.e-btn-t{{color:{INK}!important}}"
        ".e-day{display:none!important}.e-night{display:block!important;max-height:none!important}"
        "}</style></head>"
    )


def _logo(assets: str) -> str:
    """Two files, one shown: ink for paper, paper for night. The first also has a paper
    edge, invisible on paper, so it can be read where an app darkens the email itself."""
    alt = f"font-family:{SANS};font-size:18px;line-height:28px;font-weight:600;"
    return (
        f'<img class="e-day" src="{assets}/recruiter-ai.png" width="132" height="28" alt="{PRODUCT}" '
        f'style="display:block;border:0;color:{INK};{alt}">'
        f'<!--[if !mso]><!--><img class="e-night" src="{assets}/recruiter-ai-night.png" width="132" height="28" alt="{PRODUCT}" '
        f'style="display:none;max-height:0;border:0;color:{ON_NIGHT};{alt}"><!--<![endif]-->'
    )


def _footer(company: str | None, notes: Sequence[str], assets: str) -> str:
    out = "".join(_small(n) for n in notes)
    if company is None:
        return out + f'<p class="e-ink3 sans" style="{_style(13, 20, INK_3)}">Sent by {PRODUCT}</p>'
    # The words beside the mark name it, so its alt text is empty: nothing is read twice.
    return out + (
        f'<p class="e-ink3 sans" style="{_style(13, 20, INK_3)}">'
        f'<img src="{assets}/recruiter-ai-mark.png" width="16" height="16" alt="" '
        f'style="display:inline-block;vertical-align:-3px;border:0;margin:0 6px 0 0;">{POWERED_BY}</p>'
    )


# Keeps an app from filling its preview line with whatever comes after ours.
_FILLER = "&#847;&zwnj;&nbsp;" * 60


def preview_line(text: str, limit: int = 110) -> str:
    """The words beside the subject in an inbox."""
    line = one_line(text)
    return line if len(line) <= limit else line[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


def compose(
    *, app_url: str, subject: str, parts: Sequence[Part], preview: str, company: str | None = None, title: str | None = None,
    notes: Sequence[str] = (),
) -> Email:
    """One email. `company`: the recruiter's company, for anyone who isn't a Recruiter AI
    user. `title`: the heading; `notes`: small print in the footer."""
    subject, company = one_line(subject), one_line(company) or None
    assets = f"{app_url.rstrip('/')}/email"
    header = _logo(assets) if company is None else (
        f'<p dir="auto" class="e-ink serif" style="{_style(20, 28, INK, family=SERIF)}">{escape(company)}</p>'
    )
    heading = (
        f'<h1 dir="auto" class="e-ink e-title serif" style="{_style(28, 34, INK, family=SERIF, more="font-weight:400;letter-spacing:-0.2px;padding:0 0 20px;")}">'
        f"{escape(title)}</h1>" if title else ""
    )

    def band(inner: str, padding: str, *, line: bool = False) -> str:
        # The line is as wide as the words, so everything keeps one left edge.
        edge = f"border-top:1px solid {LINE};" if line else ""
        return (
            '<tr><td class="e-pad" style="padding:0 24px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="table-layout:fixed;"><tr><td class="e-line" style="{edge}padding:{padding};">{inner}</td></tr></table></td></tr>'
        )

    html = (
        _head(subject, assets)
        + f'<body class="e-bg" style="margin:0;padding:0;background-color:{PAPER};">'
        f'<div style="display:none;max-height:0;max-width:0;overflow:hidden;opacity:0;mso-hide:all;">{escape(preview_line(preview))}{_FILLER}</div>'
        f'<table role="presentation" class="e-bg" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{PAPER}" '
        f'style="background-color:{PAPER};"><tr><td align="center">'
        f'<!--[if mso]><table role="presentation" width="{WIDTH}" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="max-width:{WIDTH}px;table-layout:fixed;text-align:left;">'
        + band(header, "24px 0 20px")
        + band(heading + "".join(_part_html(p) for p in parts), "32px 0 16px", line=True)
        + band(_footer(company, notes, assets), "20px 0 40px", line=True)
        + "</table><!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>"
    )
    text = [company or PRODUCT, *([title] if title and title != subject else []), parts_text(parts), *notes,
            POWERED_BY if company else f"Sent by {PRODUCT}"]
    return Email(subject, html, "\n\n".join(text) + "\n")
