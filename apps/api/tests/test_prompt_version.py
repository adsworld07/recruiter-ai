"""T14 (partial): Twin runs record a real prompt version."""

from __future__ import annotations

import sys
from pathlib import Path

from recruiter_ai.llm import prompt_version

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_prompt_version_is_stable_and_content_derived(tmp_path, monkeypatch) -> None:
    assert prompt_version.PROMPT_VERSION.startswith("src-") and len(prompt_version.PROMPT_VERSION) == 16
    assert prompt_version.compute_prompt_version() == prompt_version.PROMPT_VERSION
    # Any change to a prompt-bearing file changes the version.
    fake_pkg = tmp_path / "recruiter_ai"
    for rel in prompt_version.PIPELINE_SOURCES:
        target = fake_pkg / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((prompt_version._PACKAGE / rel).read_bytes())
    monkeypatch.setattr(prompt_version, "_PACKAGE", fake_pkg)
    assert prompt_version.compute_prompt_version() == prompt_version.PROMPT_VERSION
    (fake_pkg / "llm/schemas.py").write_text("# edited prompt\n", encoding="utf-8")
    assert prompt_version.compute_prompt_version() != prompt_version.PROMPT_VERSION


async def test_twin_run_records_prompt_version(settings, session_factory, tmp_path, monkeypatch) -> None:
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from evals.twinlab.run import fake_gateway, load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"]
    record = await run_case(session_factory, fake_gateway(settings), EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["prompt_version"] == prompt_version.PROMPT_VERSION
