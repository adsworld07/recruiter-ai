"""The Twin speaks for itself in everything the API stores, sends or shows
(partner-ready brief, A1b). New rows are written in the first person; rows
written before 2026-12-20 are read out in the first person by `readable()`,
so old and new history sound the same. The source-wide guard for new text is
`apps/web/src/app/twin-voice.test.ts`, which scans this package too."""

from __future__ import annotations

import re
from uuid import UUID

import pytest

from tests.test_timeline_actor import _org_app
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.intelligence.explanation import first_person, readable

THIRD_PERSON = re.compile(r"\b(?:the|your) Twin\b(?!'s note)", re.IGNORECASE)

# Every stored "why" in the Twin's own voice that the app wrote before this change
# (read from an earlier simulation's database, 598 rows), and two recruiter ones.
LEGACY = {
    "The Twin reviewed the candidate's background.": "I read their background.",
    "The Twin reviewed the candidate against the confirmed requirements.": "I read them against the confirmed requirements.",
    "The Twin identified important unresolved details and planned a screening session.":
        "I found details the resume leaves unclear and planned one screening question.",
    "The Twin opened an investigation to resolve the uncertainty.": "I started screening to settle what the resume leaves unclear.",
    "The Twin prepared a targeted question to resolve the uncertainty.":
        "I drafted one question to settle it. Nothing is sent until you approve it.",
    "The Twin extracted verified evidence from the candidate's response.": "I took verified evidence from their answer.",
    "No resume was attached, so the Twin is reading the profile imported from a CSV import. It is the candidate's own description, not a resume.":
        "No resume was attached, so I'm reading the profile imported from a CSV import. It is the candidate's own description, not a resume.",
    "Nisha Recruiter: Strong Python. The Twin missed: led the payments team":
        "Nisha Recruiter: Strong Python. What I missed: led the payments team",
    "The screening question will not be sent until a recruiter approves it.": "Nothing is sent until you approve it.",
    "Rina asked the Twin to re-assess against the current criteria (version 2).":
        "Rina asked me to read them again against the current criteria (version 2).",
}


@pytest.mark.parametrize(("stored", "said"), LEGACY.items())
def test_older_rows_are_read_out_in_the_first_person(stored: str, said: str) -> None:
    assert readable(stored) == said
    assert not THIRD_PERSON.search(readable(stored))


def test_sentences_that_never_named_the_twin_are_untouched() -> None:
    for text in ("Resume received.", "Nisha Recruiter: Not enough backend depth",
                 "The approved rejection email was accepted by the email provider.",
                 "Recommended for the shortlist. Shown in the resume: Python. Twin's note: Strong."):
        assert first_person(text) == text


async def test_the_timeline_reads_an_old_row_in_the_first_person(client, session_factory) -> None:
    s = await _org_app(client, session_factory)
    async with session_factory() as ss:
        ss.add(TimelineEvent(organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]), title="Investigation Started",
                             why="The Twin opened an investigation to resolve the uncertainty.", sort_key=1, actor="twin"))
        await ss.commit()
    timeline = (await client.get(f"/v1/applications/{s['app_id']}/timeline")).json()
    row = next(e for e in timeline if e["title"] == "Investigation Started")
    assert row["why"] == "I started screening to settle what the resume leaves unclear."
    assert not any(THIRD_PERSON.search(e["why"] or "") for e in timeline), timeline
