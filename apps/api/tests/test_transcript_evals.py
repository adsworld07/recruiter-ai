"""The labelled transcripts are usable without a model, and the checker can fail."""

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.transcripts.run import check, load  # noqa: E402
from recruiter_ai.intelligence.interview_brief import BriefResult, Found, Topic, compose  # noqa: E402
from recruiter_ai.intelligence.transcript import parse  # noqa: E402


def test_every_case_names_its_candidate_and_parses() -> None:
    cases = load()
    assert len(cases) >= 4
    for case in cases:
        assert case["candidate"] in {t.speaker for t in parse(case["transcript"])}, case["id"]


def test_a_model_that_credits_the_candidate_with_everything_still_cannot_get_through() -> None:
    """The worst reading possible: every line, by anyone, offered as proof of
    every requirement. What survives is still only the candidate's own words."""
    for case in load():
        turns = parse(case["transcript"])
        reqs = [SimpleNamespace(id=n, name=n, description="", importance="must_have") for n in case["gold"]]
        worst = BriefResult(
            items=[Found(requirement=n, stance="shows", quote=t.text, turn=t.index) for n in range(1, len(reqs) + 1) for t in turns],
            other=[Topic(topic=f"Topic {t.index}", quote=t.text, turn=t.index) for t in turns])
        out = check(case, compose(worst, turns=turns, speaker=case["candidate"], requirements=reqs, states={}))
        assert out["quotes"] and not out["not_their_words"] and not out["private"], case["id"]


def test_the_checker_notices_words_that_are_not_theirs() -> None:
    case = load()[0]
    fake = {"requirements": [{"name": n, "said": []} for n in case["gold"]], "also_discussed": [{"quote": "Great, thanks."}]}
    assert check(case, fake)["not_their_words"] == ["Great, thanks."]
