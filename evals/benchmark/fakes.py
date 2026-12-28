"""Model stand-ins for mechanics-only runs, and the capture of every model input.

Fake modes say nothing about quality. They exist so the whole benchmark
(pipeline, brief, metrics, comparison, dashboard) can run without a key:

- `empty`   Twin Lab's scripted fake: no spans, no judgments. Every
            requirement is synthesized NOT_ASSESSABLE by the pipeline.
- `lexical` a deterministic keyword reader. It reads only what the pipeline
            sends (requirement lines, resume bullets, verified quotes, the
            transcript) and proposes a span when a bullet shares a word with a
            requirement's name. It is a crude model on purpose: its numbers
            describe a keyword matcher, never Recruiter AI.

`CapturingProvider` wraps any provider (fake or live) and keeps a copy of the
system prompt and every message it is sent, so a run can prove afterwards
that no label reached a model.
"""

from __future__ import annotations

import json
import re
from typing import Any

STOP = {
    "with",
    "from",
    "that",
    "this",
    "their",
    "work",
    "using",
    "production",
    "building",
    "owning",
    "running",
    "experience",
    "people",
    "real",
    "what",
    "they",
    "and",
    "the",
    "for",
}
DENIAL = re.compile(r"\b(?:no|not|never|none|without|cannot)\b|n['’]t\b", re.IGNORECASE)


def _keywords(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9.+#-]{2,}", name.lower()) if w not in STOP}


def _requirements(text: str) -> list[tuple[str, str]]:
    """(key, name) from the pipeline's requirement list: '- R1: Name (must_have): description'."""
    return re.findall(r"^- (R\d+): (.+?) \((?:must_have|preferred|nice_to_have)\)", text, re.MULTILINE)


class CapturingProvider:
    def __init__(self, inner: Any, sink: list[str]):
        self.inner, self.sink = inner, sink
        self.name = getattr(inner, "name", "provider")

    async def complete_json(self, **kwargs: Any) -> Any:
        schema = kwargs.get("schema_name", "")
        self.sink.append((schema, kwargs.get("system", "")))
        for m in kwargs.get("messages", []):
            self.sink.append((schema, m.get("content", "")))
        return await self.inner.complete_json(**kwargs)

    def __getattr__(self, item: str) -> Any:
        return getattr(self.inner, item)


class LexicalFake:
    name = "gemini"

    def __init__(self) -> None:
        self.payload: dict[str, Any] = {}

    async def complete_json(
        self, *, model: str, system: str, messages: list[dict[str, str]], json_schema: dict[str, Any], schema_name: str
    ) -> str:
        text = "\n".join(m.get("content", "") for m in messages)
        handler = getattr(self, f"_{schema_name}", None)
        return json.dumps(handler(text) if handler else {})

    def _ExtractResult(self, text: str) -> dict[str, Any]:
        resume = text.split("Resume:\n", 1)[1] if "Resume:\n" in text else ""
        bullets = [line[2:].strip() for line in resume.splitlines() if line.startswith("- ")]
        spans = []
        for key, name in _requirements(text):
            words = _keywords(name)
            hits = [b for b in bullets if words & set(re.findall(r"[a-z][a-z0-9.+#-]{2,}", b.lower()))]
            for b in hits[:2]:
                spans.append({"requirement_key": key, "verbatim_text": b, "proposed_state": "supported"})
        return {"spans": spans, "candidate_function_source_spans": []}

    def _JudgeResult(self, text: str) -> dict[str, Any]:
        match = re.search(r"Function Match: (\w+)", text)
        quotes: dict[str, list[str]] = {}
        for key, quote in re.findall(r"Requirement (R\d+)\)?:\nSource: \w+\nQuote: (.+)", text):
            quotes.setdefault(key, []).append(quote)
        judgments = []
        for key, _name in _requirements(text):
            q = quotes.get(key, [])
            state = "unknown" if not q else ("contradicted" if all(DENIAL.search(x) for x in q) else "supported")
            judgments.append({"requirement_key": key, "state": state, "reason": "lexical fake"})
        return {
            "function_match": match.group(1) if match else "unknown",
            "function_reason": "lexical fake",
            "judgments": judgments,
        }

    def _SynthesizeResult(self, text: str) -> dict[str, Any]:
        return {"decision_type": "promising", "reason": "lexical fake", "next_action": "review"}

    def _PlanInvestigationResult(self, text: str) -> dict[str, Any]:
        return {"investigate": False, "reason": "lexical fake"}

    def _PlanScreeningResult(self, text: str) -> dict[str, Any]:
        return {"purpose": "", "first_question": None, "reason": "lexical fake"}

    def _SemanticChunkingResult(self, text: str) -> dict[str, Any]:
        return {"chunks": []}

    def _BriefResult(self, text: str) -> dict[str, Any]:
        reqs = re.findall(r"^(\d+)\. (.+?): (.+)$", text, re.MULTILINE)
        turns = re.findall(r"^\[(\d+)\] (Candidate|Interviewer|Unknown speaker): (.+)$", text, re.MULTILINE)
        items = []
        for number, name, description in reqs:
            words = _keywords(f"{name} {description}")
            # The candidate's answer to the interviewer question that shares the most words with the requirement.
            best = None
            for i, (_turn, who, said) in enumerate(turns[:-1]):
                nxt = turns[i + 1]
                if who != "Interviewer" or nxt[1] != "Candidate":
                    continue
                overlap = len(words & set(re.findall(r"[a-z][a-z0-9.+#-]{2,}", said.lower())))
                if overlap and (best is None or overlap > best[0]):
                    best = (overlap, nxt)
            if best is None:
                continue
            turn, _who, answer = best[1]
            quote = max(re.split(r"(?<=[.!?;])\s", answer), key=len).strip()
            stance = "denies" if DENIAL.search(quote) else "shows"
            items.append({"requirement": int(number), "stance": stance, "quote": quote, "turn": int(turn)})
        return {"items": items, "other": []}


def empty_fake():
    """Twin Lab's scripted fake (evals/twinlab/run.py), reused unchanged."""
    from recruiter_ai.llm.providers.fake import FakeProvider

    class ScriptedFake(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            outputs = {
                "ExtractResult": {"spans": [], "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": "fake"},
                "SynthesizeResult": {"decision_type": "needs_investigation", "reason": "fake", "next_action": "review"},
                "PlanInvestigationResult": {"investigate": False, "reason": "fake"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "fake"},
                "SemanticChunkingResult": {"chunks": []},
                "BriefResult": {"items": [], "other": []},
            }
            return json.dumps(outputs.get(schema_name, {}))

    return ScriptedFake("gemini", {})
