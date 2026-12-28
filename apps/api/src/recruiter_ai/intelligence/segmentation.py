"""Deterministic resume segmentation and span location (J3, G-11).

Replaces the LLM chunking step, which asked the model to re-emit the whole
resume "verbatim" and, when a returned chunk was not found in the text, stored
the model's own wording with made-up offsets. Here every chunk is a true slice
of the extracted text: `text[start:end] == chunk.text`, always.

Evidence is located in the ORIGINAL extracted text, never in a chunk or in
model output, and stored with character offsets that reproduce it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SECTION_HEADERS = {
    "summary": "Summary",
    "profile": "Summary",
    "about": "Summary",
    "about me": "Summary",
    "objective": "Summary",
    "experience": "Experience",
    "work experience": "Experience",
    "professional experience": "Experience",
    "employment": "Experience",
    "employment history": "Experience",
    "work history": "Experience",
    "education": "Education",
    "academic background": "Education",
    "skills": "Skills",
    "technical skills": "Skills",
    "core skills": "Skills",
    "projects": "Projects",
    "personal projects": "Projects",
    "certifications": "Certifications",
    "certificates": "Certifications",
    "awards": "Awards",
    "publications": "Publications",
    "languages": "Languages",
    "volunteering": "Volunteering",
    "interests": "Interests",
}
MAX_CHUNK_CHARS = 1500


@dataclass(frozen=True)
class Segment:
    start: int
    end: int
    text: str
    section: str


def _header_label(line: str) -> str | None:
    cleaned = line.strip().strip(":").strip()
    if not cleaned or len(cleaned) > 40:
        return None
    return SECTION_HEADERS.get(cleaned.lower())


def _lines(text: str) -> list[tuple[int, int]]:
    """(start, end) of each line, end excluding the newline."""
    spans = []
    pos = 0
    for match in re.finditer(r"\n", text):
        spans.append((pos, match.start()))
        pos = match.end()
    spans.append((pos, len(text)))
    return spans


def segment_resume(text: str) -> list[Segment]:
    """Split extracted text into section-labelled blocks with exact offsets.

    Blocks break at blank lines and at recognised section headers, and long
    blocks are split at line boundaries. Leading/trailing whitespace is trimmed
    by moving the offsets, never by changing the text.
    """
    segments: list[Segment] = []
    section = "Header"
    block_start: int | None = None
    block_end = 0

    def flush() -> None:
        nonlocal block_start
        if block_start is None:
            return
        start, end = block_start, block_end
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end > start:
            segments.append(Segment(start=start, end=end, text=text[start:end], section=section))
        block_start = None

    for line_start, line_end in _lines(text):
        line = text[line_start:line_end]
        label = _header_label(line)
        if label is not None:
            flush()
            section = label
            continue
        if not line.strip():
            flush()
            continue
        if block_start is None:
            block_start = line_start
        elif line_end - block_start > MAX_CHUNK_CHARS:
            flush()
            block_start = line_start
        block_end = line_end
    flush()

    for seg in segments:  # invariant, cheap to check
        assert text[seg.start:seg.end] == seg.text
    return segments


_SKILLS_LINE = re.compile(
    r"^\s*(?:key |core |technical |professional )?(?:skills?|competenc(?:y|ies)|technologies|tools|expertise|keywords)"
    r"(?: (?:&|and) (?:tools|technologies|expertise))?\s*[:\-–|]",
    re.IGNORECASE,
)


def in_skills_list(text: str | None, start: int | None) -> bool:
    """Whether the character at `start` sits in a skills list: a "Skills"
    section, or a line such as "Skills: SaaS sales, quota attainment".

    A skills list is the candidate's own claim, not a description of work
    done, so it cannot on its own establish an experience requirement.
    """
    if not text or start is None or not (0 <= start < len(text)):
        return False
    line_start = text.rfind("\n", 0, start) + 1
    if _SKILLS_LINE.match(text[line_start:]):
        return True
    for seg in segment_resume(text):
        if seg.start <= start < seg.end:
            return seg.section == "Skills"
    return False


@dataclass(frozen=True)
class Located:
    start: int
    end: int
    match: str  # "exact" | "whitespace"


def _normalized_with_map(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace runs to one space; map each output char to its source index."""
    out: list[str] = []
    index: list[int] = []
    in_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not in_space and out:
                out.append(" ")
                index.append(i)
            in_space = True
        else:
            out.append(ch)
            index.append(i)
            in_space = False
    if out and out[-1] == " ":
        out.pop()
        index.pop()
    return "".join(out), index


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def locate_span(original: str, quote: str) -> Located | None:
    """Find `quote` in `original`; case-sensitive; whitespace differences allowed.

    Returns offsets into `original` such that
    normalize_ws(original[start:end]) == normalize_ws(quote).
    """
    if not quote or not quote.strip() or not original:
        return None
    exact = original.find(quote)
    if exact != -1:
        return Located(start=exact, end=exact + len(quote), match="exact")
    needle = normalize_ws(quote)
    haystack, index = _normalized_with_map(original)
    pos = haystack.find(needle)
    if pos == -1:
        return None
    start = index[pos]
    end = index[pos + len(needle) - 1] + 1
    return Located(start=start, end=end, match="whitespace")


def span_reproduces(original: str, quote: str, start: int, end: int) -> bool:
    return 0 <= start < end <= len(original) and normalize_ws(original[start:end]) == normalize_ws(quote)
