"""Every structured output must use a schema the Gemini API accepts.

The Search Room classifier used a map field. Gemini refuses the
`additionalProperties` it produces, so every classification failed in live use
while the fake provider in the tests accepted it (chat audit 2.1).
"""

from __future__ import annotations

import ast
import importlib
import inspect
from pathlib import Path

import pytest
from pydantic import BaseModel

import recruiter_ai
from recruiter_ai.llm.schemas import TASK_RESPONSE_MODELS
from recruiter_ai.twin.search_room.classifier import ClassificationResult

SRC = Path(recruiter_ai.__file__).parent


def _models_passed_to_the_gateway() -> dict[str, type[BaseModel]]:
    found: dict[str, type[BaseModel]] = {m.__name__: m for m in TASK_RESPONSE_MODELS.values()}
    for path in SRC.rglob("*.py"):
        source = path.read_text()
        if "complete_structured(" not in source:
            continue
        module = importlib.import_module(".".join(("recruiter_ai", *path.relative_to(SRC).with_suffix("").parts)))
        for node in ast.walk(ast.parse(source)):
            if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "complete_structured"):
                continue
            for kw in node.keywords:
                if kw.arg == "response_model" and isinstance(kw.value, ast.Name):
                    model = getattr(module, kw.value.id, None)
                    if inspect.isclass(model) and issubclass(model, BaseModel):
                        found[model.__name__] = model
    return found


def _maps(node, path="$"):
    if isinstance(node, dict):
        if node.get("additionalProperties"):
            yield path
        for key, value in node.items():
            yield from _maps(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _maps(value, f"{path}[{i}]")


MODELS = _models_passed_to_the_gateway()


def test_the_scan_finds_the_chat_models():
    assert {"ClassificationResult", "LLMSynthesisResult", "DynamicRagResult"} <= set(MODELS)


@pytest.mark.parametrize("name", sorted(MODELS))
def test_no_structured_output_uses_a_map(name):
    assert list(_maps(MODELS[name].model_json_schema())) == []


def test_states_are_read_as_entries_or_as_a_map():
    entries = ClassificationResult(intent="candidate_search", characteristic_states=[{"name": "Python", "state": "unknown"}])
    as_map = ClassificationResult(intent="candidate_search", characteristic_states={"Python": "unknown"})
    assert entries == as_map
