"""A minimal text PDF writer for synthetic resumes.

The repository already builds PDFs by hand in tests (tests/test_hidden_text.py)
and reads them with pdfplumber in the product (intelligence/resume.py). This
module uses the same technique, so the benchmark needs no new dependency:
Helvetica, one text line per `Tj`, pages of 52 lines, ASCII only.
"""

from __future__ import annotations

import textwrap

LINES_PER_PAGE = 52
WRAP = 92


def _escape(line: str) -> bytes:
    if not line.isascii():
        raise ValueError(f"synthetic resume PDFs are ASCII only: {line!r}")
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("ascii")


def _wrapped(text: str) -> list[str]:
    out: list[str] = []
    for raw in text.splitlines():
        if not raw.strip():
            out.append("")
            continue
        indent = "  " if raw.startswith("- ") else ""
        out += textwrap.wrap(raw, WRAP, subsequent_indent=indent, break_on_hyphens=False, break_long_words=False) or [
            ""
        ]
    return out


def text_pdf(text: str, *, title: str = "Synthetic resume") -> bytes:
    lines = _wrapped(text)
    pages = [lines[i : i + LINES_PER_PAGE] for i in range(0, len(lines), LINES_PER_PAGE)] or [[]]
    objects: list[bytes] = []
    # 1 catalog, 2 pages, 3 font, 4 info; then (page, content) pairs.
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Title (" + _escape(title) + b") /Producer (Recruiter AI Benchmark Lab, synthetic) >>")
    for i, page in enumerate(pages):
        ops = [b"BT", b"/F1 10 Tf", b"14 TL", b"50 760 Td"]
        for line in page:
            ops.append(b"(" + _escape(line) + b") Tj T*")
        ops.append(b"ET")
        stream = b"\n".join(ops)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {6 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info 4 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out
