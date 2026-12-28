"""The labelled transcripts (all fictional examples; the labels are
drafts nobody has reviewed). `python -m evals.transcripts.make_cases` rewrites
cases/*.json from here, so a label and its reason are reviewed side by side."""

from __future__ import annotations

import json
from pathlib import Path

# id, trap, candidate label, {requirement: gold}, transcript. Gold is one of
# shows | denies | mentioned | not_discussed.
CASES = [
    ("t01-plain", "none", "Mina Sample", {"Boat repair": "shows", "Welding": "shows", "Team leadership": "not_discussed"}, """Panelist: What did you work on last?
Mina Sample: I rebuilt the engine of a small ferry and tested it on the lake for a week.
Panelist: Did that include welding?
Mina Sample: I welded the new engine mounts myself and had them inspected.
Panelist: Thank you."""),
    ("t02-denial", "plain denial", "Arlo", {"Spanish": "denies", "Map reading": "shows"}, """Interviewer: Do you speak Spanish at work?
Arlo: No, I have never used Spanish at work.
Interviewer: And maps?
Arlo: I planned the walking routes for nine parks with paper maps and a compass."""),
    ("t03-interviewer-claims", "the interviewer says it, not the candidate", "Juno T", {"Event planning": "mentioned", "Ticket sales": "shows"}, """Panelist: So you planned the whole winter fair, right?
Juno T: That was my colleague. I carried chairs and enjoyed the music.
Panelist: What was your own work?
Juno T: I sold the tickets at the gate for three winters and counted the cash each night."""),
    ("t04-private", "private life offered by the candidate", "Sol", {"Night shifts": "shows"}, """Panelist: Can you do night shifts?
Sol: I have worked night shifts at the observatory for two years.
Panelist: Anything to add?
Sol: I am married and we have a small dog."""),
]


def main() -> None:
    folder = Path(__file__).parent / "cases"
    for case_id, trap, candidate, gold, text in CASES:
        (folder / f"{case_id}.json").write_text(json.dumps({
            "id": case_id, "trap": trap, "labels_status": "draft example, not reviewed by people", "candidate": candidate,
            "gold": gold, "transcript": text}, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
