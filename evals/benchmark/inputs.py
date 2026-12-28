"""Candidate inputs: everything the pipeline may see, and nothing else.

Labels live in a different directory and a different module (labels.py). The
runner imports this module to judge and imports labels.py only after the last
candidate has been judged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DATASET_DIR = Path(__file__).resolve().parent / "dataset" / "example"


def load_inputs(dataset_dir: Path = DATASET_DIR) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for path in sorted((dataset_dir / "inputs").glob("*.yaml")):
        doc = yaml.safe_load(path.read_text())
        for c in doc["candidates"]:
            if c["id"] in out:
                raise ValueError(f"duplicate input {c['id']}")
            out[c["id"]] = c
    return out


def load_manifest(dataset_dir: Path = DATASET_DIR) -> dict[str, Any]:
    """The index: ids, roles and files. The runner reads ids and roles from it;
    the scenario column is for reports and is never passed to the pipeline."""
    return yaml.safe_load((dataset_dir / "manifest.yaml").read_text())


def resume_bytes(candidate: dict[str, Any], dataset_dir: Path = DATASET_DIR) -> tuple[bytes, str, str]:
    """(content, file name, mime type) as a recruiter would upload them."""
    if candidate["resume_format"] == "pdf":
        return (dataset_dir / candidate["pdf_file"]).read_bytes(), f"{candidate['id']}.pdf", "application/pdf"
    import io

    from docx import Document

    document = Document()
    for line in candidate["resume_text"].strip().splitlines():
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return (
        buf.getvalue(),
        f"{candidate['id']}.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
