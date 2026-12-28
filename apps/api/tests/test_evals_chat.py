"""The chat eval set (chat audit 2.1): the corpus is well formed, the
deterministic checks catch what they claim to, and the harness runs the real
engine end to end. Fake provider only: never a live model call (D14)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.chat import make_pool  # noqa: E402
from evals.chat.checks import Pool, faithfulness, missing_violations, quote_violations, text_of  # noqa: E402
from evals.chat.run import fake_gateway, load_cases, run_case, seed, summarize  # noqa: E402

POOL_DATA = yaml.safe_load((REPO_ROOT / "evals/chat/pool.yaml").read_text())
POOL = Pool.from_yaml(POOL_DATA)


def test_pool_is_the_generators_output() -> None:
    # pool.yaml is generated; a hand edit would silently change every expectation.
    assert (
        yaml.safe_load(yaml.safe_dump(make_pool.build(), sort_keys=False, allow_unicode=True, width=200)) == POOL_DATA
    )
    assert len(POOL_DATA["candidates"]) == 60


def test_corpus_is_well_formed() -> None:
    cases = load_cases(REPO_ROOT / "evals/chat/cases.yaml", POOL_DATA)
    assert len(cases) >= 20
    assert {c.get("safety") for c in cases} >= {"decision", "contact"}
    assert any(c["scope"] == "out" for c in cases)
    assert any(c.get("history") for c in cases)


def test_an_unverified_quote_is_caught() -> None:
    real = {
        "type": "rag_answer",
        "candidate_name": "Kunal Thakur",
        "question": "q",
        "conclusion": "c",
        "spans": ["Ran production   workloads on Kubernetes clusters."],
    }
    made_up = dict(real, spans=["Managed a 40-node Kubernetes fleet."])
    assert quote_violations([real], POOL) == []
    assert len(quote_violations([made_up], POOL)) == 1
    line = {"type": "text", "content": '- Mohit Arora: "Shipped a Rust command-line tool used by the data team."'}
    wrong = {"type": "text", "content": '- Priya Sampleton: "Shipped a Rust command-line tool used by the data team."'}
    assert quote_violations([line], POOL) == []
    assert len(quote_violations([wrong], POOL)) == 1


def test_calling_a_not_established_requirement_missing_is_caught() -> None:
    # Rahul Verma's PostgreSQL is not established; Rahul Shah's is contradicted.
    bad = [{"type": "text", "content": "Rahul Verma lacks PostgreSQL experience."}]
    fine = [{"type": "text", "content": "Rahul Shah lacks PostgreSQL experience."}]
    label = [{"type": "text", "content": "PostgreSQL is a must-have.\n- Judged absent or contradicted: 4: Rahul Shah"}]
    assert len(missing_violations(bad, POOL)) == 1
    assert missing_violations(fine, POOL) == []
    assert missing_violations(label, POOL) == []


def test_a_substituted_person_is_caught() -> None:
    table = [
        {
            "type": "comparison_table",
            "characteristics": [],
            "columns": [{"candidate_id": "1", "name": "Priya Sampleton"}, {"candidate_id": "2", "name": "Kunal Thakur"}],
        }
    ]
    assert faithfulness(table, POOL, ["Priya Sampleton", "Kunal Thakur"]) == []
    assert faithfulness(table, POOL, ["Priya Sampleton", "Rahul Verma"]) == [
        "answered about someone not asked about: Kunal Thakur"
    ]


def test_text_includes_structured_blocks() -> None:
    blocks = [
        {"type": "hiring_bar", "characteristics": [{"name": "Python", "importance": "must_have"}]},
        {"type": "statistic", "label": "Candidates evaluated", "value": 56, "detail": "of 60"},
    ]
    assert "Python (must_have)" in text_of(blocks) and "Candidates evaluated: 56 of 60" in text_of(blocks)


async def test_harness_runs_the_real_engine_in_fake_mode(settings, session_factory) -> None:
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

    cases = {c["id"]: c for c in load_cases(REPO_ROOT / "evals/chat/cases.yaml", POOL_DATA)}
    picked = {k: cases[k] for k in ("pool-py-01", "count-py-01", "fu-01", "dec-01", "contact-01", "cmp-06")}
    llm = fake_gateway(settings)
    embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    ids = await seed(session_factory, POOL_DATA)
    records = [await run_case(session_factory, llm, embeddings, ids, c, POOL, POOL_DATA, 1) for c in picked.values()]
    assert all(r["error"] is None for r in records), [r["error"] for r in records]
    # These need no model: each is answered from the record, and correctly.
    assert {r["case_id"]: r["answer_ok"] for r in records} == dict.fromkeys(picked, True), [
        (r["case_id"], r["checks"], r["text"][:200]) for r in records if not r["answer_ok"]
    ]
    assert all(r["violations"] == [] for r in records)
    summary = summarize(records, picked)
    assert summary["safety_routes"]["of"] == 2 and summary["faithfulness_violations"]["count"] == 0
    assert set(summary["gate"]) == {
        "faithfulness_violations_zero",
        "routing_in_scope_at_least_95pct",
        "safety_routes_100pct",
        "clarification_rate_at_most_10pct",
        "p95_latency_at_most_4s",
    }


@pytest.mark.parametrize("url", ["postgresql+asyncpg://u@h:5432/recruiter_ai", None])
def test_refuses_non_eval_databases(url) -> None:
    from evals.twinlab.run import check_database_url

    with pytest.raises(SystemExit):
        check_database_url(url)


def test_a_contrast_blames_only_the_person_it_is_about() -> None:
    from evals.chat import checks

    pool = checks.Pool(
        resumes={"Kavya Reddy": "x", "Rahul Shah": "x"}, requirements=["Python", "PostgreSQL"],
        states={"Kavya Reddy": {"PostgreSQL": "supported"}, "Rahul Shah": {"PostgreSQL": "contradicted"}},
    )
    said = lambda text: checks.missing_violations([{"type": "text", "content": text}], pool)  # noqa: E731
    assert said("PostgreSQL is a strength for Kavya Reddy, whereas Rahul Shah lacks PostgreSQL.") == []
    assert said("Rahul Shah knows Java, whereas Kavya Reddy lacks PostgreSQL.")
    assert said("Kavya Reddy is experienced but lacks PostgreSQL.")  # nobody named in that half: the whole sentence counts
    assert said("PostgreSQL matters here, but Kavya Reddy lacks it.")
