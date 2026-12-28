"""Prompt provenance until prompts live in versioned files (T14, G-12).

`PROMPT_VERSION` is a short hash of the source files that contain the
pipeline's prompts, structured-output schemas and decision rules. It is
recorded on every Twin run, so a decision can be tied to the exact prompt
code that produced it; any prompt change yields a new value. The Twin Lab
harness hashes the same files.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parents[1]  # .../recruiter_ai
PIPELINE_SOURCES = (
    "twin/runtime.py",
    "agents/shortlisting.py",
    "agents/investigation.py",
    "intelligence/eligibility.py",
    "intelligence/verifier.py",
    "intelligence/requirement_identity.py",
    "intelligence/segmentation.py",
    "intelligence/function_taxonomy.py",
    "intelligence/fairness.py",
    "intelligence/explanation.py",
    "intelligence/understand.py",
    "intelligence/screening.py",
    # G1 / audit G4: interview evidence can change a judgment, so its prompts and rules are versioned too.
    "intelligence/interview_brief.py",
    "intelligence/transcript.py",
    "intelligence/interview_evidence.py",
    "twin/interview_rejudge.py",
    "llm/schemas.py",
    "llm/config.py",
)


def compute_prompt_version() -> str:
    digest = hashlib.sha256()
    for rel in PIPELINE_SOURCES:
        digest.update(rel.encode())
        digest.update((_PACKAGE / rel).read_bytes())
    return "src-" + digest.hexdigest()[:12]


PROMPT_VERSION = compute_prompt_version()
