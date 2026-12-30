"""Sample people stay fictional (every address uses a reserved domain), the
extension reads no website, and the benchmark holds only the small example set,
never a private answer key."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})")
# RFC 2606 / 6761 names, which can never belong to anyone.
RESERVED = re.compile(r"(?:^|\.)(?:example|invalid|test|localhost|example\.(?:com|org|net))$", re.IGNORECASE)
ALLOWED = {
    "trademarkrequest@linkedin.com",  # the public address the brand notes tell you to write to
    "recruiter_ai@db.internal",  # user@host in a database URL, not an address
}
SKIP = (".lock", "package-lock.json", ".svg", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".zip", ".woff2", ".mp4", ".webm")


def _files() -> list[Path]:
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [ROOT / f for f in out.splitlines() if not f.endswith(SKIP) and (ROOT / f).is_file()]


def test_every_email_address_uses_a_reserved_domain() -> None:
    bad = {
        f"{m.group(0)} in {path.relative_to(ROOT)}"
        for path in _files()
        for m in EMAIL.finditer(path.read_text(errors="ignore"))
        if m.group(0) not in ALLOWED and not RESERVED.search(m.group(1))
    }
    assert not bad, sorted(bad)[:20]


def test_the_extension_reads_no_website() -> None:
    """The LinkedIn and Naukri page readers were removed. Nothing brings them back quietly."""
    extension = ROOT / "apps/extension"
    code = [p for p in _files() if p.is_relative_to(extension) and p.suffix in {".ts", ".json", ".html", ".mjs"} and ".test." not in p.name]
    assert code
    for path in code:
        text = path.read_text()
        assert not re.search(r"(?:linkedin|naukri)\.com", text, re.IGNORECASE), path.name
        assert not re.search(r'"(?:activeTab|scripting|tabs)"|chrome\.(?:tabs|scripting)', text) or path.name == "package.mjs", path.name


def test_the_benchmark_holds_only_the_example_set() -> None:
    dataset = ROOT / "evals/benchmark/dataset"
    assert [p.name for p in dataset.iterdir() if p.is_dir()] == ["example"]
    assert yaml.safe_load((dataset / "example/manifest.yaml").read_text())["dataset_version"] == "example-v1"
