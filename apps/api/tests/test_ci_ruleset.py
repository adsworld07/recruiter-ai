"""The branch ruleset must require the check that CI really reports."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def test_the_ruleset_requires_the_check_that_ci_really_reports() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    rules = json.loads((ROOT / ".github/main-ruleset.json").read_text())
    by_type = {r["type"]: r.get("parameters", {}) for r in rules["rules"]}
    [check] = by_type["required_status_checks"]["required_status_checks"]
    assert check["context"] == ci["jobs"]["ci-summary"]["name"]
    assert set(ci["jobs"]) - {"ci-summary"} == set(ci["jobs"]["ci-summary"]["needs"])  # and it covers every job
    assert rules["enforcement"] == "active" and rules["bypass_actors"] == []
    assert {"pull_request", "deletion", "non_fast_forward"} <= set(by_type)
