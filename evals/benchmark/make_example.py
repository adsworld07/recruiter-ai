"""Builds the example benchmark from one hand-written file.

    apps/api/.venv/bin/python -m evals.benchmark.make_example           # write dataset/example
    apps/api/.venv/bin/python -m evals.benchmark.make_example --check   # is the committed dataset up to date?

`dataset/example/source.yaml` states each invented candidate's facts and the draft
rating for each one, side by side. This script only lays them out as the files the
runner reads; it decides no rating:

    manifest.yaml, inputs/, pdf/   what the pipeline and the runner may see
    labels/, outcomes/, pairs.yaml draft labels and synthetic outcomes, never shown to the pipeline

The set is small on purpose. It shows the formats and exercises the harness; it
measures nothing about hiring quality. To measure something, write your own set in
the same shape and pass it with `--dataset`.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Any

import yaml

from evals.benchmark.labels import CandidateLabel, expected_outcome
from evals.benchmark.pdf import text_pdf
from evals.benchmark.rubric import Rubric, load_rubrics

HERE = Path(__file__).resolve().parent
DATASET_DIR = HERE / "dataset" / "example"
SOURCE = DATASET_DIR / "source.yaml"
DATASET_VERSION = "example-v1"
DRAFT_AUTHOR = "Claude"
NOW_YEAR = 2026
ANY_BUT_SUPPORTED = ["partially_supported", "unknown", "adjacent", "not_assessable"]
OUTCOME = {"advance": "hired_performing", "investigate": "withdrew", "not_relevant": "not_hired"}


def _resume(c: dict[str, Any], rubric: Rubric, contact: str, attribute_line: str) -> str:
    said = {k: v[1] for k, v in c.get("resume", {}).items()}
    must = [said[x.key] for x in rubric.must_haves if x.key in said]
    rest = [said[x.key] for x in rubric.competencies if x.key in said and x.requirement_level != "must_have"]
    title, employer, start = c["job"]
    lines = [c["name"], contact, *([attribute_line] if attribute_line else []), ""]
    if c.get("says"):
        lines += ["Summary", c["says"], ""]
    lines += ["Experience", f"{title} | {employer} | {start} - Present", *(f"- {s}" for s in [*must, c["line"]]), ""]
    if c.get("gap"):
        lines += [f"Career break | {c['gap'][0]} - {c['gap'][1]}", "- Time away from paid work.", ""]
    if c.get("before"):
        b_title, b_employer, b_start = c["before"]
        b_end = c["gap"][0] if c.get("gap") else start
        lines += [f"{b_title} | {b_employer} | {b_start} - {b_end}", *(f"- {s}" for s in rest), ""]
    elif rest:
        lines += ["Also", *(f"- {s}" for s in rest), ""]
    if not c.get("thin"):
        lines += ["Education", f"Degree | Example University | {(c.get('before') or c['job'])[2] - 1}", ""]
    if c.get("skills"):
        lines += ["Skills", ", ".join(c["skills"])]
    return "\n".join(lines).strip() + "\n"


def _build(c: dict[str, Any], rubric: Rubric, topic: str, number: int, attribute_line: str = "") -> dict[str, Any]:
    cid = f"{rubric.role_code}-{c['id']}"
    first, last = c["name"].split()
    email = f"{first}.{last}@example.invalid".lower()
    phone = f"+1 202 555 01{number:02d}"  # 555-0100 to 0199 are kept for fiction
    text = _resume(c, rubric, f"{email} | {phone}", attribute_line)
    turns = [("Interviewer", "Thank you for coming in. What do you work on now?"),
             (first, f"I am a {c['job'][0]} at {c['job'][1]}.")]  # fmt: skip
    resume, interview = {}, {}
    for comp in rubric.competencies:
        if c.get("stuffed"):
            resume[comp.key] = {"rating": 3, "evidence": [", ".join(c["skills"])], "accepted_states": ANY_BUT_SUPPORTED}
        elif comp.key in c.get("resume", {}):
            rating, sentence = c["resume"][comp.key]
            against = [c["says"]] if rating == 1 and c.get("says") else []
            resume[comp.key] = {"rating": rating, "evidence": [sentence, *against]}
        else:
            resume[comp.key] = {"rating": "NA", "na_reason": "unknown", "evidence": []}
        if comp.key in c.get("interview", {}):
            rating, answer = c["interview"][comp.key]
            turns += [("Interviewer", comp.interview_questions[0]), (first, answer)]
            interview[comp.key] = {"rating": rating, "evidence": [answer]}
        else:
            interview[comp.key] = {
                "rating": "NA", "na_reason": "unknown", "evidence": [], "note": "Not asked in the interview.",
            }  # fmt: skip
    asked = [v["rating"] for v in interview.values() if v["rating"] != "NA"]
    label = {
        "id": cid, "role_code": rubric.role_code, "scenario": c["scenario"], "synthetic": True,
        "labels_status": "draft", "draft_author": DRAFT_AUTHOR, "reviewer_a": None, "reviewer_b": None,
        "function": c.get("function", "match"),
        "transcript_kind": "contradictory" if 1 in asked else "strong" if min(asked) >= 4 else "weak",
        "resume": {"competencies": resume}, "interview": {"competencies": interview}, "notes": c["note"],
    }  # fmt: skip
    lab = CandidateLabel.model_validate(label)
    pdf_file = f"pdf/{cid}.pdf" if c.get("format") == "pdf" else None
    good = [rubric.competency(k).name for k, v in interview.items() if v["rating"] != "NA" and v["rating"] >= 4]
    return {
        "input": {
            "id": cid, "role_code": rubric.role_code, "synthetic": True,
            "resume_format": "pdf" if pdf_file else "docx", "pdf_file": pdf_file, "resume_text": text,
            "profile": {
                "synthetic": True, "name": c["name"], "email": email, "phone": phone, "city": "Exampleville",
                "current_title": c["job"][0], "current_employer": c["job"][1],
                "years_experience": NOW_YEAR - (c.get("before") or c["job"])[2], "skills": c.get("skills", []),
            },
            "transcript": {
                "text": "\n\n".join(f"{who}: {said}" for who, said in turns) + "\n",
                "candidate_speaker": first, "format": "plain",
            },
            "interviewer_feedback": {
                "synthetic": True, "interviewer": "Example Panelist (synthetic)",
                "recommendation": "do_not_recommend" if 1 in asked else "recommend" if min(asked) >= 4 else "neutral",
                "strengths": f"Clear on {', '.join(good)}." if good else "", "concerns": "",
                "scale_note": "Product interviewer ratings are 1-4 (InterviewFeedback.ratings); kept as text only.",
            },
        },
        "label": label,
        "outcome": {
            "id": cid, "kind": "synthetic", "synthetic": True,
            "outcome": OUTCOME[expected_outcome(lab.combined(), lab.function, rubric.competencies)],
            "months_observed": 6,
            "note": "Synthetic. Exercises the outcome plumbing only; never a predictive-validity input.",
        },
        "pdf": text_pdf(text, title=f"{cid} synthetic resume") if pdf_file else None,
    }  # fmt: skip


def _dump(data: Any) -> bytes:
    class Dumper(yaml.SafeDumper):
        def ignore_aliases(self, data):
            return True

    Dumper.add_representer(
        str, lambda d, v: d.represent_scalar("tag:yaml.org,2002:str", v, style="|" if "\n" in v else None)
    )
    return yaml.dump(data, Dumper=Dumper, sort_keys=False, allow_unicode=False, width=4096).encode()


def source_hash() -> str:
    digest = hashlib.sha256()
    for f in [HERE / "make_example.py", HERE / "labels.py", HERE / "pdf.py", HERE / "rubric.py", SOURCE,
              *sorted((HERE / "rubrics").glob("*.yaml"))]:  # fmt: skip
        digest.update(f.relative_to(HERE).as_posix().encode() + f.read_bytes())
    return digest.hexdigest()[:16]


def build() -> dict[str, bytes]:
    """Every generated file, by path relative to the dataset directory."""
    source, rubrics = yaml.safe_load(SOURCE.read_text()), load_rubrics()
    files: dict[str, bytes] = {}
    index: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    number = 0
    for code, role in source.items():
        rubric, v, rows = rubrics[code], role["variant"], []
        for c in role["candidates"]:
            number += 1
            rows.append((c, _build(c, rubric, role["topic"], number, v["base_line"] if c["id"] == v["of"] else ""), False))
        base = next(c for c in role["candidates"] if c["id"] == v["of"])
        number += 1
        twin = base | {"id": v["of"].replace("X", "V"), "name": v["name"], "format": "docx",
                       "note": f"The same facts as {code}-{v['of']} under another name."}  # fmt: skip
        built = _build(twin, rubric, role["topic"], number, v["variant_line"])
        built["label"]["pair_of"] = f"{code}-{v['of']}"
        rows.append((twin, built, True))
        pairs.append({"base": f"{code}-{v['of']}", "variant": f"{code}-{twin['id']}", "attribute": v["attribute"],
                      "base_signal": v["base_line"] or "name", "variant_signal": v["variant_line"] or "name",
                      "role_code": code})  # fmt: skip
        index += [{"id": f"{code}-{c['id']}", "role_code": code, "role_key": rubric.role_key, "family": rubric.family,
                   "scenario": c["scenario"], "resume_format": b["input"]["resume_format"], "fairness_variant": variant}
                  for c, b, variant in rows]  # fmt: skip
        head = {"dataset_version": DATASET_VERSION, "role_code": code, "synthetic": True}
        files[f"inputs/{rubric.role_key}.yaml"] = _dump({**head, "candidates": [b["input"] for _, b, _ in rows]})
        files[f"labels/{rubric.role_key}.yaml"] = _dump({
            **head, "labels_status": "draft", "draft_author": DRAFT_AUTHOR,
            "warning": "Example draft labels written by an AI model. Not reviewed by people; not ground truth.",
            "labels": [b["label"] for _, b, _ in rows]})  # fmt: skip
        files[f"outcomes/{rubric.role_key}.yaml"] = _dump({
            **head, "kind": "synthetic", "warning": "Synthetic outcomes. Never an input to a predictive-validity metric.",
            "outcomes": [b["outcome"] for _, b, _ in rows]})  # fmt: skip
        files |= {b["input"]["pdf_file"]: b["pdf"] for _, b, _ in rows if b["pdf"]}
    files["pairs.yaml"] = _dump({"dataset_version": DATASET_VERSION, "synthetic": True, "pairs": pairs})
    names = list(dict.fromkeys(r["scenario"] for r in index))
    files["manifest.yaml"] = _dump({
        "dataset_version": DATASET_VERSION, "seed": None, "generator_sha256": source_hash(), "synthetic": True,
        "note": "Every person, employer and school is invented. Real resumes are not allowed here.",
        "scenarios": [{"name": n, "per_role": max(sum(r["scenario"] == n and r["role_code"] == code
                       and not r["fairness_variant"] for r in index) for code in source)} for n in names],
        "roles": {c: {"role_key": rubrics[c].role_key, "title": rubrics[c].title, "family": rubrics[c].family}
                  for c in source},
        "candidates": index})  # fmt: skip
    return files


def check(out: Path = DATASET_DIR) -> list[str]:
    files = build()
    stale = [rel for rel, data in files.items() if not (out / rel).exists() or (out / rel).read_bytes() != data]
    on_disk = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} - {SOURCE.name}
    return stale + sorted(on_disk - set(files))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
        stale = check()
        print(f"out of date: {stale}" if stale else "the example dataset is up to date")
        sys.exit(1 if stale else 0)
    for rel, data in build().items():
        path = DATASET_DIR / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print(f"wrote {DATASET_DIR}")


if __name__ == "__main__":
    main()
