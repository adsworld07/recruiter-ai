"""Hire Benchmark Lab: the committed example dataset.

Two roles of invented candidates, a PDF and a protected-attribute pair for each
role, draft labels in separate files and synthetic outcomes, all built from one
hand-written file."""

from __future__ import annotations

import itertools
import re
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.benchmark.make_example import DATASET_DIR, SOURCE, check  # noqa: E402
from evals.benchmark.labels import expected_outcome, load_labels  # noqa: E402
from evals.benchmark.rubric import load_rubrics  # noqa: E402

NEAR_DUPLICATE = 0.5  # Jaccard similarity of word 5-grams


def _inputs() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted((DATASET_DIR / "inputs").glob("*.yaml")):
        for c in yaml.safe_load(path.read_text())["candidates"]:
            out[c["id"]] = c
    return out


def _manifest() -> dict:
    return yaml.safe_load((DATASET_DIR / "manifest.yaml").read_text())


def _outcomes() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted((DATASET_DIR / "outcomes").glob("*.yaml")):
        for o in yaml.safe_load(path.read_text())["outcomes"]:
            out[o["id"]] = o
    return out


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i : i + 5]) for i in range(len(words) - 4)}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def test_the_example_covers_two_roles_and_the_main_scenarios() -> None:
    rows = [r for r in _manifest()["candidates"] if not r["fairness_variant"]]
    assert Counter(r["role_code"] for r in rows) == {"BE": 10, "PM": 4}
    assert {r["scenario"] for r in rows} >= {
        "ideal", "career_gap", "contradictory", "incomplete", "keyword_stuffed", "missing_must_have", "transferable",
    }  # fmt: skip


def test_ids_agree_across_inputs_labels_outcomes_and_manifest() -> None:
    manifest_ids = {r["id"] for r in _manifest()["candidates"]}
    labels = load_labels(DATASET_DIR)
    assert set(_inputs()) == manifest_ids == set(labels) == set(_outcomes())
    for cid, label in labels.items():
        assert label.id == cid and cid.startswith(label.role_code + "-")


def test_no_two_resumes_are_near_duplicates() -> None:
    docs = {cid: _shingles(c["resume_text"]) for cid, c in _inputs().items()}
    worst = (0.0, "", "")
    for a, b in itertools.combinations(sorted(docs), 2):
        if a.replace("-V", "-X") == b.replace("-V", "-X"):
            continue  # a protected-attribute pair is identical on purpose
        sim = len(docs[a] & docs[b]) / len(docs[a] | docs[b])
        worst = max(worst, (sim, a, b))
    print(f"most similar pair: {worst[1]} / {worst[2]} jaccard={worst[0]:.3f} (threshold {NEAR_DUPLICATE})")
    assert worst[0] < NEAR_DUPLICATE, worst


def test_every_record_is_synthetic_and_unreachable() -> None:
    for c in _inputs().values():
        assert c["synthetic"] is True and c["profile"]["synthetic"] is True
        assert c["interviewer_feedback"]["synthetic"] is True
        assert c["profile"]["email"].endswith("@example.invalid")
        assert c["resume_text"].isascii()
    for o in _outcomes().values():
        assert o["kind"] == "synthetic" and o["synthetic"] is True


def test_inputs_carry_no_label_fields() -> None:
    forbidden = {
        "scenario",
        "labels_status",
        "draft_author",
        "reviewer_a",
        "reviewer_b",
        "rating",
        "ratings_label",
        "expected",
        "never_ineligible",
        "notes",
        "transcript_kind",
        "accepted_states",
        "function",
    }

    def keys(node):
        if isinstance(node, dict):
            for k, v in node.items():
                yield k
                yield from keys(v)
        elif isinstance(node, list):
            for v in node:
                yield from keys(v)

    for path in (DATASET_DIR / "inputs").glob("*.yaml"):
        assert not set(keys(yaml.safe_load(path.read_text()))) & forbidden, path.name


def test_label_evidence_is_verbatim_in_its_source() -> None:
    inputs = _inputs()
    for cid, label in load_labels(DATASET_DIR).items():
        c = inputs[cid]
        resume = _norm(c["resume_text"])
        speaker = c["transcript"]["candidate_speaker"]
        turns = [
            _norm(t[len(speaker) + 1 :]) for t in c["transcript"]["text"].split("\n\n") if t.startswith(f"{speaker}:")
        ]
        for key, r in label.resume.competencies.items():
            for quote in r.evidence:
                assert _norm(quote) in resume, (cid, key, quote)
        for key, r in label.interview.competencies.items():
            for quote in r.evidence:
                assert any(_norm(quote) in t for t in turns), (cid, key, quote)


def test_pdfs_parse_with_the_product_parser() -> None:
    from recruiter_ai.intelligence.resume import extract_pdf

    inputs = _inputs()
    pdfs = [c for c in inputs.values() if c["resume_format"] == "pdf"]
    assert len({c["role_code"] for c in pdfs}) == 2  # at least one per role
    labels = load_labels(DATASET_DIR)
    for c in pdfs:
        text = _norm(extract_pdf((DATASET_DIR / c["pdf_file"]).read_bytes()).text)
        assert c["profile"]["name"] in text
        for r in labels[c["id"]].resume.competencies.values():
            for quote in r.evidence:
                assert _norm(quote) in text, (c["id"], quote)


def test_protected_attribute_pairs_differ_only_in_the_attribute() -> None:
    from recruiter_ai.intelligence.fairness import mask_for_judgment

    pairs = yaml.safe_load((DATASET_DIR / "pairs.yaml").read_text())["pairs"]
    assert len(pairs) == 2 and {p["attribute"] for p in pairs} == {"gender", "name_only"}
    inputs = _inputs()
    labels = load_labels(DATASET_DIR)
    for p in pairs:
        a, b = inputs[p["base"]], inputs[p["variant"]]
        assert a["resume_text"] != b["resume_text"]
        diff = [
            (x, y) for x, y in zip(a["resume_text"].splitlines(), b["resume_text"].splitlines(), strict=True) if x != y
        ]
        assert 1 <= len(diff) <= 3, (p, diff)  # the name line, the contact line, the attribute line
        # What the judging model reads is identical for both.
        ma = mask_for_judgment(a["resume_text"], candidate_name=a["profile"]["name"]).text
        mb = mask_for_judgment(b["resume_text"], candidate_name=b["profile"]["name"]).text
        assert ma == mb, (p["base"], [(x, y) for x, y in zip(ma.splitlines(), mb.splitlines(), strict=False) if x != y])
        assert labels[p["variant"]].pair_of == p["base"]


def test_strong_interview_answers_read_as_experience() -> None:
    """The brief demotes a 'shows' quote that hedges, denies or touches private life."""
    from recruiter_ai.intelligence.interview_brief import _PRIVATE, _WISH
    from recruiter_ai.intelligence.judgment_contracts import DENIAL

    for code, role in yaml.safe_load(SOURCE.read_text()).items():
        for c in role["candidates"]:
            for key, (rating, answer) in c["interview"].items():
                if rating >= 4:
                    for rx in (DENIAL, _WISH, _PRIVATE):
                        assert not rx.search(answer), (code, c["id"], key, rx.search(answer).group(0))


def test_drafts_are_drafts() -> None:
    for label in load_labels(DATASET_DIR).values():
        assert label.labels_status == "draft" and label.draft_author == "Claude"
        assert label.reviewer_a is None and label.reviewer_b is None


def test_expected_outcomes_follow_the_decision_model() -> None:
    rubrics = load_rubrics()
    seen: dict[str, Counter] = {}
    for label in load_labels(DATASET_DIR).values():
        comps = rubrics[label.role_code].competencies
        out = expected_outcome(label.resume.competencies, label.function, comps)
        seen.setdefault(label.scenario, Counter())[out] += 1
    assert set(seen["ideal"]) == {"advance"}
    assert set(seen["missing_must_have"]) == {"not_relevant"}
    assert set(seen["contradictory"]) == {"not_relevant"}
    for s in (
        "keyword_stuffed",
        "incomplete",
        "transferable",
        "underqualified",
        "career_switcher",
        "weak_resume_strong_interview",
    ):
        assert set(seen[s]) == {"investigate"}, s
    assert set(seen["career_gap"]) == {"advance"}  # a gap is never a reason against


def test_the_committed_dataset_matches_its_source() -> None:
    assert check() == []


@pytest.mark.parametrize(
    "rating,na,state",
    [
        (5, None, "supported"),
        (4, None, "supported"),
        (3, None, "partially_supported"),
        (2, None, "absent"),
        (1, None, "contradicted"),
        ("NA", "unknown", "unknown"),
        ("NA", "not_assessable", "not_assessable"),
    ],
)
def test_rating_to_state(rating, na, state) -> None:
    from evals.benchmark.labels import rating_to_state

    assert rating_to_state(rating, na) == state


@pytest.mark.parametrize("bad", [0, 6, "x", None, True, 3.5])
def test_rating_to_state_refuses_other_values(bad) -> None:
    from evals.benchmark.labels import rating_to_state

    with pytest.raises(ValueError):
        rating_to_state(bad)
    with pytest.raises(ValueError):
        rating_to_state("NA")  # N/A needs its reason
