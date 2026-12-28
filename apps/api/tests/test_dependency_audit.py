"""F8 (CTO review 2026-12-23): the dependency audit gate. One advisory (pillow,
CVE-2026-137940) has no fixed release. It is accepted by name, only while that is
true, and only because nothing we ship can reach it."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.audit_gate import refused

API = Path(__file__).resolve().parents[1]
PILLOW = "GHSA-rr9w-vmjp-9cg9"


def found(package: str, vuln: str, fixed: list[str], aliases: tuple[str, ...] = ()) -> dict:
    return {"dependencies": [{"name": package, "version": "13.0.0", "vulns": [
        {"id": vuln, "fix_versions": fixed, "aliases": list(aliases)}]}]}


@pytest.mark.parametrize(("report", "stops"), [
    (found("pillow", PILLOW, []), False),
    (found("pillow", "CVE-2026-137940", [], (PILLOW,)), False),
    (found("pillow", PILLOW, ["13.0.1"]), True),  # a fix is out: take it
    (found("pillow", "GHSA-something-else", []), True),
    (found("httpx", PILLOW, []), True),
    ({"dependencies": [{"name": "httpx", "version": "1", "vulns": []}]}, False),
])
def test_only_the_named_advisory_without_a_fix_passes(report, stops) -> None:
    assert bool(refused(report)) is stops


@pytest.mark.parametrize("report", [{}, {"dependencies": []}])
def test_an_audit_that_checked_nothing_does_not_pass(report) -> None:
    assert refused(report)


def test_nothing_we_ship_can_reach_the_pillow_bug() -> None:
    """The bug needs PIL.ImageMath. No module of ours or of a library loads it."""
    code = "import recruiter_ai.http.app, recruiter_ai.worker, recruiter_ai.intelligence.file_reader, pdfplumber, sys; print('PIL.ImageMath' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=API,
                         env={"PYTHONPATH": "src", "APP_ENV": "test", "PATH": "/usr/bin:/bin"}, timeout=60)
    assert out.stdout.strip().endswith("False"), out.stderr[-500:]
    places = [API / "src", *(Path(p) for p in sys.path if p.endswith("site-packages"))]
    users = [f for place in places for f in place.rglob("*.py")
             if "PIL" not in f.parts and "ImageMath" in f.read_text(errors="ignore")]
    assert users == []


def test_ci_uses_the_gate() -> None:
    ci = (API.parents[1] / ".github/workflows/ci.yml").read_text()
    assert "audit_gate.py" in ci and "--ignore-vuln" not in ci
