"""Decide whether a pip-audit JSON report stops the build. Used by CI.

    pip-audit ... --format json -o report.json; python scripts/audit_gate.py report.json

Everything stops it, except an advisory named here, and that only until a fixed
version is published.
"""

from __future__ import annotations

import json
import sys

# package -> advisory ids, with the reason we can live with each.
NO_FIX_YET = {
    # A crash in PIL.ImageMath integer division. Nothing we ship uses ImageMath
    # (tests/test_dependency_audit.py), and résumés are read in their own process.
    "pillow": {"GHSA-rr9w-vmjp-9cg9", "CVE-2026-137940"},
}


def refused(report: dict) -> list[str]:
    packages = report.get("dependencies") or []
    if not packages:
        return ["the audit checked no packages"]
    out = []
    for package in packages:
        for vuln in package.get("vulns", []):
            ids = {vuln["id"], *vuln.get("aliases", [])}
            fixed = vuln.get("fix_versions") or []
            if fixed or not ids & NO_FIX_YET.get(package["name"], set()):
                out.append(f"{package['name']} {package['version']}: {vuln['id']}, fixed in {', '.join(fixed) or 'no version yet'}")
            else:
                print(f"accepted until a fix is published: {package['name']} {vuln['id']}")
    return out


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        problems = refused(json.load(f))
    print("\n".join(problems) or "Python dependency audit passed.")
    sys.exit(1 if problems else 0)
