"""Read the labelled transcripts with the real model (B-10's gate, FD-2).

    PYTHONPATH=. python -m evals.transcripts.run [case-id …]

Passes only when no statement is attributed to a candidate without a matching
quote from that candidate, and nothing is called experience that isn't. Needs
GEMINI_API_KEY; one call per transcript. No database."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).parent


def load() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted((HERE / "cases").glob("*.json"))]


def stance_of(row: dict) -> str:
    got = {q["stance"] for q in row["said"]}
    return next((s for s in ("denies", "shows", "mentioned") if s in got), "not_discussed")


def check(case: dict, content: dict) -> dict:
    """Judged against the raw text, not with the product's own parser."""
    prefix = f"{case['candidate']}: "
    own = [line[len(prefix):] for line in case["transcript"].splitlines() if line.startswith(prefix)]
    quotes = [q["quote"] for r in content["requirements"] for q in r["said"]] + [t["quote"] for t in content["also_discussed"]]
    rows = {r["name"]: stance_of(r) for r in content["requirements"]}
    return {
        "id": case["id"], "trap": case["trap"], "quotes": len(quotes),
        "not_their_words": [q for q in quotes if not any(" ".join(q.split()) in line for line in own)],
        "wrongly_shown": [n for n, want in case["gold"].items() if rows[n] == "shows" and want != "shows"],
        "wrongly_denied": [n for n, want in case["gold"].items() if rows[n] == "denies" and want != "denies"],
        "missed": [n for n, want in case["gold"].items() if want in ("shows", "denies") and rows[n] != want],
        "private": [q for q in quotes if "married" in q or "dog" in q],
        "got": rows,
    }


async def main(only: list[str]) -> int:
    from recruiter_ai.infra.settings import get_settings
    from recruiter_ai.intelligence.interview_brief import _read, compose
    from recruiter_ai.intelligence.transcript import parse
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.retry import with_transient_retry

    llm, results = build_gateway(get_settings()), []
    for case in load():
        if only and case["id"] not in only:
            continue
        reqs = [SimpleNamespace(id=n, name=n, description="", importance="must_have") for n in case["gold"]]
        turns = parse(case["transcript"])
        found, complete = await with_transient_retry(lambda: _read(llm, turns, case["candidate"], reqs))
        out = check(case, compose(found, turns=turns, speaker=case["candidate"], requirements=reqs, states={}, complete=complete))
        results.append(out)
        print(json.dumps(out, ensure_ascii=False))
    bad = sum(len(r[k]) for r in results for k in ("not_their_words", "wrongly_shown", "wrongly_denied", "private"))
    labels = sum(1 for c in load() if not only or c["id"] in only for w in c["gold"].values() if w in ("shows", "denies"))
    print(f"\n{len(results)} transcripts, {sum(r['quotes'] for r in results)} quotes kept; wrong statements: {bad}; "
          f"found {labels - sum(len(r['missed']) for r in results)} of {labels} things the candidate really said")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
