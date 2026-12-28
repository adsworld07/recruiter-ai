"""Read an interview transcript into who said what (B-10). No model, no guessing.

.vtt (Zoom, Teams, Meet), .srt and plain text with "Name: words" or
"Name  0:03" lines. Words without a speaker belong to nobody: they are kept as
speaker None and can never be attributed to the candidate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_CUE = re.compile(r"^\s*(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}\s*-->")
_VOICE = re.compile(r"<v(?:\.[\w.]+)?\s+([^>]+)>(.*?)(?=</v>|<v[\s.]|$)", re.DOTALL)
_TAG = re.compile(r"<[^>]{1,60}>")
_TIME = r"[\[(]?\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?[\])]?"
_NAME = r"[^\W\d_][^:\n<>]{0,48}?"
_LABELLED = re.compile(rf"^\s*(?:{_TIME}\s*[-–—]?\s*)?({_NAME})\s*(?:{_TIME})?\s*:(?:\s+(.*)|\s*)$")
_ALONE = re.compile(rf"^\s*({_NAME})\s+{_TIME}\s*$")
_NOT_A_NAME = re.compile(r"[,.!?;]\s|[!?;]|//|https?$", re.IGNORECASE)


@dataclass(frozen=True)
class Turn:
    index: int
    speaker: str | None
    text: str


def _label(name: str) -> str | None:
    name = " ".join(name.split()).strip("*-–— ")
    return name if name and len(name.split()) <= 5 and not _NOT_A_NAME.search(name) else None


def _blocks(text: str) -> list[list[str]]:
    blocks: list[list[str]] = [[]]
    for line in text.splitlines():
        if line.strip():
            blocks[-1].append(line)
        elif blocks[-1]:
            blocks.append([])
    return [b for b in blocks if b]


def parse(text: str) -> list[Turn]:
    """Speaker turns in order; consecutive words by one speaker are one turn."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
    timed = any(_CUE.match(line) for line in text.split("\n"))
    said: list[tuple[str | None, str]] = []
    for block in _blocks(text):
        if timed:
            cue = next((i for i, line in enumerate(block) if _CUE.match(line)), None)
            if cue is None:
                continue  # WEBVTT header, NOTE, STYLE
            block = block[cue + 1:]
            voices = [(v.group(1).strip(), v.group(2)) for v in _VOICE.finditer("\n".join(block))]
            if voices:
                said += [(_label(who), _TAG.sub("", words)) for who, words in voices]
                continue
            block = [_TAG.sub("", line) for line in block]
        speaker: str | None = None  # a new paragraph or cue without a name is nobody's
        for line in block:
            m, alone = _LABELLED.match(line), _ALONE.match(line)
            if alone and _label(alone.group(1)):
                speaker, line = _label(alone.group(1)), ""
            elif m and _label(m.group(1)):
                speaker, line = _label(m.group(1)), m.group(2) or ""
            said.append((speaker, line))
    turns: list[Turn] = []
    for who, words in said:
        words = " ".join(words.split())
        if not words:
            continue
        if turns and turns[-1].speaker == who:
            turns[-1] = Turn(turns[-1].index, who, f"{turns[-1].text} {words}")
        else:
            turns.append(Turn(len(turns), who, words))
    return turns


def speakers(turns: list[Turn]) -> list[dict[str, Any]]:
    """Each speaker with a line of theirs, so the recruiter can say who is who."""
    out: dict[str, dict[str, Any]] = {}
    for t in turns:
        if t.speaker:
            row = out.setdefault(t.speaker, {"name": t.speaker, "turns": 0, "sample": ""})
            row["turns"] += 1
            if len(t.text) > len(row["sample"]):
                row["sample"] = t.text[:140]
    return list(out.values())
