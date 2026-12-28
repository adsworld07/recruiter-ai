"""A candidate's own words, as a client may read them.

A quote is there to show the work. Family, health and time away are the
candidate's own business and say nothing about whether they can do the job, so
that part of a line is left out; so is what is left of a contact line once the
contact details are hidden. Nothing is reworded: pieces are only taken away.
"""

from __future__ import annotations

import re
from datetime import date

from recruiter_ai.domain.compensation import HIDDEN
from recruiter_ai.intelligence.work_history import title_beside, work_dates

_THEIRS = r"(?:(?:an?|my|his|her|their|our|the|two|three|elderly|ageing|aging|ill|sick|unwell|young|new)\s+){0,3}"
_FAMILY = (r"(?:parents?|mother|father|mum|mom|dad|child|children|kids?|son|daughter|baby|husband|wife|spouse|partner|"
           r"grandparents?|grandmother|grandfather|relatives?|family(?:\s+member)?)\b(?!['’]s?\s)")
_PRIVATE = re.compile(
    rf"\b(?:car(?:e|ing|ed)\s+(?:for|of)|look(?:ing|ed)?\s+after|rais(?:e|ing|ed)|bring(?:ing)?\s+up|support(?:ing)?)\s+{_THEIRS}{_FAMILY}"
    rf"|\b{_THEIRS}(?:family(?:\s+member)?|parent|mother|father|mum|mom|dad|child|son|daughter|husband|wife|partner)['’]s\s+(?:care|illness|health|treatment)\b"
    r"|\bcareer\s+(?:break|gap)\b"
    r"|\btime\s+(?:away|off|out)\s+(?:for|to|from|after|due|following|with)\b"
    r"|\b(?:years?|months?)\s+(?:away|off|out)\b(?:\s+(?:from|of)\s+work\b)?(?!\s+(?:from|of|the)\b)"
    r"|\b(?:from|after|on|during|took|taking|following|for|my)\s+(?:an?\s+|my\s+)?(?:maternity|paternity|parental|adoption|sick|medical|carer['’]?s|compassionate)\s+leave\b"
    r"|\b(?:family|personal|health|medical)\s+(?:reasons?|emergency|circumstances|issues?)\b"
    r"|\b(?:bereavement|pregnan\w+|marriage|married|divorced?|widow\w*)\b"
    r"|\b(?:recover\w*|recuperat\w*)\s+from\s+(?:an?\s+|my\s+)?(?:surgery|operation|illness|injury|accident|cancer|stroke)\b"
    r"|\bmy\s+(?:own\s+)?(?:illness|surgery|disability|health|condition)\b", re.IGNORECASE)
# Leave to have or bring up a child is private however it is put ("with a year of maternity leave"),
# unless the line is about running it for other people.
_LEAVE = re.compile(
    r"(?<!\bprocessed )(?<!\badministered )(?<!\bmanaged )(?<!\bhandled )(?<!\bapproved )"
    r"\b(?:maternity|paternity|parental|adoption)\s+leave\b"
    r"(?!\s+(?:track|polic|scheme|cover|pay|module|software|request|management|administration|program|calculator|tool|"
    r"process|case|quer|record|benefit|system|feature|product|entitlement|rules|law|for\s+\d))", re.IGNORECASE)
# The same said as a bare heading or bullet, and what is left once an illness is taken out.
_BIRTH, _CARE = r"(?:maternity|paternity|parental)", r"(?:child\s?care|care\s?giving|parenting)"
_ON_ITS_OWN = re.compile(rf"\W*(?:{_BIRTH}\s+break|{_BIRTH}(?:\s+break)?\s*(?:and|&|/)\s*{_CARE}|{_CARE}\s*(?:and|&|/)\s*{_BIRTH}(?:\s+break)?"
                         r"|(?:(?:now|fully)\s+)*back\s+(?:at|to|in)\s+work)\W*", re.IGNORECASE)
_CONTACT_LABEL = re.compile(r"(?:e-?mail|phone|mobile|mob|tel|telephone|contact|linkedin|github|web(?:site)?)\s*:?", re.IGNORECASE)
_LEFT_OUT = re.compile(r" Not counted: .*?\.(?= You asked for )", re.DOTALL)
_ONLY_DATES = re.compile(r"(?:[\W\d_]|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b|\b(?:present|now|current|to|till|until|date)\b)*", re.IGNORECASE)
_BETWEEN = re.compile(r"(\s*[|•·;]\s*|,\s+|\.\s+|\s+[-–—]\s+)")


def for_client(quote: str) -> str | None:
    """The quote without anything private; None when nothing about the work is left."""
    pieces = _BETWEEN.split(quote)
    kept: list[str] = []
    cut = False
    for i in range(0, len(pieces), 2):
        piece = pieces[i]
        if not piece.replace(HIDDEN, "").strip(" .,") or (HIDDEN in quote and _CONTACT_LABEL.fullmatch(piece.strip())):
            continue  # what is left of a contact line; the town beside it stays
        if _PRIVATE.search(piece) or _LEAVE.search(piece) or _ON_ITS_OWN.fullmatch(piece):
            cut = True
            continue
        kept.append((pieces[i - 1] if kept else "") + piece)
    # A quote can span two bullets, and a PDF leaves no space between them.
    words = re.sub(r"\s*•\s*", " · ", "".join(kept).strip(" \n•"))
    return words if words and (not cut or len(re.findall(r"[^\W\d_]{2,}", words)) > 1) else None


def sum_for_client(note: str) -> str:
    """The years, added up. Which jobs weren't counted is between the Twin and the recruiter."""
    return _LEFT_OUT.sub("", note)


def says_more_than_dates(quote: str) -> bool:
    return not _ONLY_DATES.fullmatch(quote)


def job_now(text: str | None, today: date | None = None) -> str | None:
    """The job the resume says they do now, on its own line's words."""
    text = text or ""
    today = today or date.today()
    this_month = today.year * 12 + today.month
    held = [(j, title) for j in work_dates(text, today).jobs if j.ends == this_month and (title := j.title or title_beside(j, text))]
    if not held:
        return None
    job, title = max(held, key=lambda h: h[0].begins)
    line = " ".join(re.sub(r"^\s*[-–•*]\s+", "", text[slice(*job.line)]).split())
    if title in line:
        return line
    # Title and employer on one line, the dates on the next: both lines, as written.
    above = text[:job.line[0]].rstrip().rsplit("\n", 1)[-1].strip()
    return f"{above if above.startswith(title) and len(above) <= 120 else title}, {line}"
