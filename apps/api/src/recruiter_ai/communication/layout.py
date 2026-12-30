"""The one layout every Recruiter AI email uses (docs/DESIGN_SYSTEM.md, "Email").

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
GROUND, PANEL, TEXT, TEXT_2, TEXT_3, RULE = "#f3f5f4", "#ffffff", "#16201c", "#43504a", "#596660", "#dbe1de"
ACTION, ON_ACTION = "#14523f", "#ffffff"
# Dark mode exists only in email, so these live here. The button turns light, with dark words.
DARK_GROUND, DARK_PANEL, DARK_TEXT, DARK_TEXT_2, DARK_RULE = "#0f1613", "#17201c", "#eef3f0", "#adbab4", "#2f3b36"
DARK_ACTION, DARK_ON_ACTION = "#9ad4bc", "#0f1613"

HEAD = "'Schibsted Grotesk',Arial,Helvetica,sans-serif"
SANS = "'IBM Plex Sans',Arial,Helvetica,sans-serif"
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


def _text_link(url: str, inner: str, *, colour: str = TEXT) -> str:
    css = "e-text3" if colour == TEXT_3 else "e-text"
    return _anchor(url, inner, css, f"color:{colour};text-decoration:underline;{_WRAP}")


def _paragraph(text: str) -> str:
    # dir="auto": a message written in Urdu or Arabic reads from the right.
    return f'<p dir="auto" class="e-text2 sans" style="{_style(16, 26, TEXT_2, more="padding:0 0 16px;")}">{_lines(text)}</p>'


def _prose(text: str) -> str:
    return "".join(_paragraph(p.strip("\n")) for p in text.split("\n\n") if p.strip())


def _row(label: str, value: str) -> str:
    shown = _text_link(value, escape(value)) if _WEB_LINK.fullmatch(value) else escape(value)
    cell = f"border-top:1px solid {RULE};padding:11px 0;vertical-align:top;"
    return (
        f'<tr><td class="e-text3 e-rule sans" width="84" style="{_style(14, 22, TEXT_3)}{cell}">{escape(label)}</td>'
        f'<td dir="auto" class="e-text e-rule sans" style="{_style(16, 22, TEXT)}{cell}">{shown}</td></tr>'
    )


def _facts(text: str) -> str:
    out: list[str] = []
    rows: list[str] = []
    bullets: list[str] = []

    def flush() -> None:
        if rows:
            out.append(
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="e-rule" '
                f'style="table-layout:fixed;border-bottom:1px solid {RULE};margin:4px 0 20px;">{"".join(rows)}</table>'
            )
        if bullets:
            out.append(
                f'<ul class="e-text sans" style="{_style(16, 24, TEXT, more="padding:0 0 16px 20px;")}">'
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
        f'<tr><td class="e-rule" style="border-top:1px solid {RULE};padding:16px 0;">'
        f'<p dir="auto" class="sans" style="{_style(16, 24, TEXT, more="font-weight:600;")}">{_text_link(i.url, escape(i.title))}</p>'
        + "".join(f'<p dir="auto" class="e-text2 sans" style="{_style(15, 23, TEXT_2, more="padding:4px 0 0;")}">{escape(x)}</p>' for x in i.lines)
        + "</td></tr></table>"
        for i in items
    )


def _button(b: Button) -> str:
    # The colour is on the cell, so Outlook (which ignores padding on links) still draws a button.
    label = _anchor(
        b.url, escape(b.label), "e-btn-t sans",
        f"display:inline-block;padding:13px 24px;font-family:{SANS};font-size:16px;line-height:22px;font-weight:600;"
        f"color:{ON_ACTION};text-decoration:none;border-radius:6px;",
    )
    small = _style(13, 20, TEXT_3, more="padding:12px 0 20px;")
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 0;"><tr>'
        f'<td class="e-btn" bgcolor="{ACTION}" style="background-color:{ACTION};border-radius:6px;mso-padding-alt:13px 24px;">{label}</td>'
        "</tr></table>"
        f'<p class="e-text3 sans" style="{small}">Or open this link: {_text_link(b.url, escape(b.url), colour=TEXT_3)}</p>'
    )


def _small(text: str, *, colour: str = TEXT_3) -> str:
    parts, at = [], 0
    for m in _WEB_LINK.finditer(text):
        url = m[0].rstrip(".,;:)")
        parts += [_lines(text[at:m.start()]), _text_link(url, escape(url), colour=colour)]
        at = m.start() + len(url)
    parts.append(_lines(text[at:]))
    return f'<p class="e-text3 sans" style="{_style(14, 22, colour, more="padding:0 0 16px;")}">{"".join(parts)}</p>'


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


_EXT = "unicode-range:U+100-130,U+132-151,U+154-2BA,U+1E00-1E9F,U+1EF2-1EFF"


def _head(subject: str, assets: str) -> str:
    def face(family: str, file: str, weight: str, only: str = "") -> str:
        return (f"@font-face{{font-family:'{family}';font-style:normal;font-weight:{weight};"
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
        "<style>.sans{font-family:Arial,sans-serif!important}.head{font-family:Arial,sans-serif!important}</style><![endif]-->"
        "<!--[if !mso]><!--><style>"
        + face("Schibsted Grotesk", "schibsted-grotesk-latin", "400 900")
        + face("Schibsted Grotesk", "schibsted-grotesk-latin-ext", "400 900", _EXT)
        + face("IBM Plex Sans", "ibm-plex-sans-latin", "100 700")
        + face("IBM Plex Sans", "ibm-plex-sans-latin-ext", "100 700", _EXT)
        + "</style><!--<![endif]-->"
        "<style>:root{color-scheme:light dark;supported-color-schemes:light dark}"
        "body{margin:0;padding:0;-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}"
        "@media (max-width:480px){.e-pad{padding-left:20px!important;padding-right:20px!important}.e-title{font-size:23px!important;line-height:29px!important}}"
        "@media (prefers-color-scheme:dark){"
        f".e-bg{{background-color:{DARK_GROUND}!important}}.e-panel{{background-color:{DARK_PANEL}!important}}"
        f".e-text,.e-text2{{color:{DARK_TEXT}!important}}.e-text3{{color:{DARK_TEXT_2}!important}}.e-rule{{border-color:{DARK_RULE}!important}}"
        f".e-top{{border-top-color:{DARK_ACTION}!important}}.e-btn{{background-color:{DARK_ACTION}!important}}.e-btn-t{{color:{DARK_ON_ACTION}!important}}"
        ".e-day{display:none!important}.e-night{display:block!important;max-height:none!important}"
        "}</style></head>"
    )


def _logo(assets: str) -> str:
    """Two files, one shown: dark words for the light email, light words for dark mode. The first
    also has a pale edge, invisible on the ground, for apps that darken the email themselves."""
    alt = f"font-family:{SANS};font-size:18px;line-height:28px;font-weight:700;"
    return (
        f'<img class="e-day" src="{assets}/recruiter-ai.png" width="132" height="28" alt="{PRODUCT}" '
        f'style="display:block;border:0;color:{TEXT};{alt}">'
        f'<!--[if !mso]><!--><img class="e-night" src="{assets}/recruiter-ai-night.png" width="132" height="28" alt="{PRODUCT}" '
        f'style="display:none;max-height:0;border:0;color:{DARK_TEXT};{alt}"><!--<![endif]-->'
    )


def _footer(company: str | None, notes: Sequence[str], assets: str) -> str:
    out = "".join(_small(n) for n in notes)
    if company is None:
        return out + f'<p class="e-text3 sans" style="{_style(13, 20, TEXT_3)}">Sent by {PRODUCT}</p>'
    # The words beside the mark name it, so its alt text is empty: nothing is read twice.
    return out + (
        f'<p class="e-text3 sans" style="{_style(13, 20, TEXT_3)}">'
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
        f'<p dir="auto" class="e-text head" style="{_style(18, 28, TEXT, family=HEAD, more="font-weight:700;")}">{escape(company)}</p>'
    )
    heading = (
        f'<h1 dir="auto" class="e-text e-title head" style="{_style(26, 32, TEXT, family=HEAD, more="font-weight:700;letter-spacing:-0.4px;padding:0 0 18px;")}">'
        f"{escape(title)}</h1>" if title else ""
    )

    def band(inner: str, padding: str) -> str:
        return f'<tr><td class="e-pad" style="padding:{padding};">{inner}</td></tr>'

    def panel(inner: str) -> str:
        # The message is a white sheet under an evergreen rule; who sent it and why sit around it.
        return (
            f'<tr><td class="e-pad e-panel e-rule e-top" bgcolor="{PANEL}" style="background-color:{PANEL};border:1px solid {RULE};'
            f'border-top:4px solid {ACTION};padding:32px 32px 16px;">{inner}</td></tr>'
        )

    html = (
        _head(subject, assets)
        + f'<body class="e-bg" style="margin:0;padding:0;background-color:{GROUND};">'
        f'<div style="display:none;max-height:0;max-width:0;overflow:hidden;opacity:0;mso-hide:all;">{escape(preview_line(preview))}{_FILLER}</div>'
        f'<table role="presentation" class="e-bg" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{GROUND}" '
        f'style="background-color:{GROUND};"><tr><td align="center">'
        f'<!--[if mso]><table role="presentation" width="{WIDTH}" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="max-width:{WIDTH}px;table-layout:fixed;text-align:left;">'
        + band(header, "28px 32px 16px")
        + panel(heading + "".join(_part_html(p) for p in parts))
        + band(_footer(company, notes, assets), "20px 32px 40px")
        + "</table><!--[if mso]></td></tr></table><![endif]--></td></tr></table></body></html>"
    )
    text = [company or PRODUCT, *([title] if title and title != subject else []), parts_text(parts), *notes,
            POWERED_BY if company else f"Sent by {PRODUCT}"]
    return Email(subject, html, "\n\n".join(text) + "\n")
