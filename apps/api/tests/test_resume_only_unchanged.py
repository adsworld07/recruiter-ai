"""G1 rule 7: a candidate with no interview evidence is judged exactly as before.

The golden file was written by this same test on origin/main at 9dcf81b, the
commit before G1 (G1_WRITE_GOLDEN=1). It holds, for three resume-only
candidates read through the real pipeline with a deterministic model: every
evidence row, judgment, decision and timeline line, and every byte sent to the
model (ids and dates normalised). Any difference fails.

Rewritten on 2026-12-24 (recruiter run) for two intended changes to what is sent:
the judge's rule 8 about place, and screening gaps labelled G1, G2 so a question
is filed under the gap it asks about. Every evidence row, judgment, decision and
timeline line stayed as it was at 9dcf81b.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from tests.interview_rejudge_support import RESUME, ScriptedModel, gateway, read_candidate, snapshot

GOLDEN = Path(__file__).parent / "fixtures" / "g1_resume_only_golden.json"

RESUMES = {
    "kubernetes_unknown": RESUME,
    "everything_shown": RESUME.replace(
        "- Mentored 3 engineers", "- Moved our Kubernetes workloads to 12 newer machines over one weekend.\n- Mentored 3 engineers"),
    "kubernetes_denied": RESUME.replace(
        "- Mentored 3 engineers", "- I have not used Kubernetes; our platform team ran it.\n- Mentored 3 engineers"),
}

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.+]+")


def _normalised(inputs: list[tuple[str, str]]) -> list[list[str]]:
    out = []
    for schema, text in inputs:
        text = _DATE.sub("<date>", _UUID.sub("<id>", text))
        if "Judgments:\n" in text:
            # The product lists judgments to the synthesis step in database order, and
            # judgments written in one transaction share a time, so their order varies
            # from run to run on origin/main too. The set of lines must be identical.
            head, _, rest = text.partition("Judgments:\n")
            text = head + "Judgments:\n" + "\n".join(sorted(rest.split("\n")))
        out.append([schema, text])
    return out


async def _observed(session_factory, settings) -> dict:
    out = {}
    for name, resume in RESUMES.items():
        model = ScriptedModel()
        ids = await read_candidate(session_factory, gateway(settings, model), resume=resume, tag=name)
        out[name] = {"result": await snapshot(session_factory, ids), "model_inputs": _normalised(model.inputs)}
    return out


@pytest.mark.asyncio
async def test_resume_only_is_byte_identical(session_factory, settings) -> None:
    observed = await _observed(session_factory, settings)
    if os.environ.get("G1_WRITE_GOLDEN") == "1":
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(observed, indent=1, sort_keys=True))
        pytest.skip("golden written")
    golden = json.loads(GOLDEN.read_text())
    lanes = {k: [d["lane"] for d in v["result"]["decisions"]] for k, v in golden.items()}
    assert lanes == {"kubernetes_unknown": ["2"], "everything_shown": ["1"], "kubernetes_denied": ["3"]}
    for name in RESUMES:
        assert observed[name]["result"] == golden[name]["result"], name
        assert observed[name]["model_inputs"] == golden[name]["model_inputs"], name
