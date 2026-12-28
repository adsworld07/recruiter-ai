"""Hire Benchmark Lab. See docs/BENCHMARK_LAB.md.

The benchmark measures the product code in the same checkout, so that
checkout's apps/api/src goes first on the import path (an installed copy of
recruiter_ai elsewhere would otherwise be measured instead).
"""

import sys
from pathlib import Path

_API_SRC = str(Path(__file__).resolve().parents[2] / "apps" / "api" / "src")
if _API_SRC not in sys.path:
    sys.path.insert(0, _API_SRC)
