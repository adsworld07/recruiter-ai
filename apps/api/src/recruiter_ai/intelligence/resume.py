import io
from dataclasses import dataclass

import pdfplumber
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

# A document with fewer letters/digits than this has no usable text layer.
MIN_ALNUM_CHARS = 30
# A PDF whose pages carry images but average fewer letters/digits than this
# per page is treated as scanned/image-only.
MIN_ALNUM_PER_IMAGE_PAGE = 40


# AI-8: text a human reader cannot see (white, microscopic or off-page) is a
# known way to plant instructions for an AI screener. It is removed before
# any model reads the resume and can never become evidence.
MIN_VISIBLE_FONT_PT = 2.0


@dataclass(frozen=True)
class PdfText:
    text: str
    pages: int
    pages_with_images: int
    hidden_chars: int = 0


def _is_near_white(color) -> bool:
    if color is None:
        return False
    values = color if isinstance(color, (list, tuple)) else (color,)
    try:
        numbers = [float(v) for v in values]
    except (TypeError, ValueError):
        return False
    if len(numbers) == 1:  # grayscale: 1 = white
        return numbers[0] >= 0.95
    if len(numbers) == 3:  # RGB
        return all(v >= 0.95 for v in numbers)
    if len(numbers) == 4:  # CMYK: 0,0,0,0 = white
        return all(v <= 0.05 for v in numbers)
    return False


def _pdf_char_visible(obj, width: float, height: float) -> bool:
    if obj.get("object_type") != "char":
        return True
    if float(obj.get("size") or 0) < MIN_VISIBLE_FONT_PT:
        return False
    if _is_near_white(obj.get("non_stroking_color")):
        return False
    x0, x1, top, bottom = (float(obj.get(k, 0)) for k in ("x0", "x1", "top", "bottom"))
    return x1 > 0 and x0 < width and bottom > 0 and top < height


_COLUMN_GAP_PT = 9.0  # wider than any space between words


def _in_columns(page) -> str | None:
    """The text of a page set in two columns, one column after the other. None for any other page.

    Read straight across, a sidebar's lines land between a job's title and its dates. A page is in
    columns only when both sides of an empty strip carry section headings of their own: dates set
    against the right margin, or headings in the left margin, are still read across.
    """
    from recruiter_ai.intelligence.segmentation import _header_label

    words = page.extract_words(x_tolerance=2, y_tolerance=3)
    if len(words) < 12:
        return None
    rows: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if rows and abs(w["top"] - rows[-1][0]["top"]) <= 1.5:
            rows[-1].append(w)
        else:
            rows.append([w])
    spans = []  # pieces of a row with a real gap between them
    for row in rows:
        row.sort(key=lambda w: w["x0"])
        pieces = [[row[0]]]
        for before, w in zip(row, row[1:], strict=False):
            if w["x0"] - before["x1"] >= _COLUMN_GAP_PT:
                pieces.append([w])
            else:
                pieces[-1].append(w)
        spans += [(p[0]["x0"], p[-1]["x1"], min(w["top"] for w in p), max(w["bottom"] for w in p), " ".join(w["text"] for w in p)) for p in pieces]
    headings = [s for s in spans if _header_label(s[4]) is not None]
    best = None
    for at in sorted({s[0] for s in headings}):  # a right-hand column starts where its headings do
        edge = at - 1
        left = [s for s in spans if s[1] <= edge]
        right = [s for s in spans if s[0] >= edge]
        across = [s for s in spans if s[0] < edge < s[1]]
        if any(s in headings for s in left) and len(right) >= 4 and len(left) >= 4 and len(across) * 4 <= len(spans):
            if best is None or len(across) < len(best[1]):
                best = (edge, across)
    if best is None:
        return None
    edge, across = best
    # Lines set across the whole page (a name, a summary) split it into bands, each read left then right.
    bands, top = [], 0.0
    for s in sorted(across, key=lambda s: s[2]):
        bands += [(top, s[2] - 0.1, False), (s[2] - 0.1, s[3], True)]
        top = s[3]
    bands.append((top, float(page.height) + 1, False))

    def read(upper: float, lower: float, x0: float, x1: float) -> str:
        part = page.filter(lambda o: o.get("object_type") != "char" or (
            upper <= (o["top"] + o["bottom"]) / 2 < lower and x0 <= (o["x0"] + o["x1"]) / 2 < x1))
        return part.extract_text(x_tolerance=2, y_tolerance=3) or ""

    wide = float(page.width) + 1
    out = []
    for upper, lower, whole in bands:
        out += [read(upper, lower, 0, wide)] if whole else [read(upper, lower, 0, edge), read(upper, lower, edge, wide)]
    return "\n".join(t for t in out if t.strip())


def extract_pdf(file_bytes: bytes, *, max_pages: int | None = None) -> PdfText:
    """Extract the VISIBLE text of a PDF, with text-layer stats (G-21, AI-8).

    A document from a stranger is opened through `file_reader`, which calls this
    in a process of its own. With `max_pages`, a longer document is not read at
    all: the result has one page too many and no text."""
    text_chunks = []
    pages = 0
    image_pages = 0
    hidden = 0
    with pdfplumber.open(io.BytesIO(file_bytes), pages=range(1, max_pages + 2) if max_pages else None) as pdf:
        if max_pages and len(pdf.pages) > max_pages:
            return PdfText(text="", pages=len(pdf.pages), pages_with_images=0)
        for page in pdf.pages:
            pages += 1
            if page.images:
                image_pages += 1
            width, height = float(page.width), float(page.height)
            hidden += sum(
                1 for ch in page.chars if not ch.get("text", "").isspace() and not _pdf_char_visible(ch, width, height)
            )
            visible = page.filter(lambda obj: _pdf_char_visible(obj, width, height))
            extracted = _in_columns(visible) or visible.extract_text(x_tolerance=2, y_tolerance=3)
            if extracted:
                text_chunks.append(extracted)
            page.close()  # what a page was parsed into is many times its text
    return PdfText(text="\n\n".join(text_chunks), pages=pages, pages_with_images=image_pages, hidden_chars=hidden)


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract character-faithful text from a PDF."""
    return extract_pdf(file_bytes).text


def _table_lines(table: Table) -> tuple[list[str], int]:
    lines = []
    hidden = 0
    for row in table.rows:
        cells: list[str] = []
        for cell in row.cells:
            parts = []
            for paragraph in cell.paragraphs:
                text, h = _paragraph_text(paragraph)
                parts.append(text)
                hidden += h
            value = "\n".join(parts).strip()
            if value and (not cells or cells[-1] != value):  # merged cells repeat
                cells.append(value)
        if cells:
            lines.append(" | ".join(cells))
    return lines, hidden


@dataclass(frozen=True)
class DocxText:
    text: str
    hidden_chars: int = 0


def _run_visible(run) -> bool:
    font = run.font
    if font.hidden:
        return False
    if font.size is not None and font.size.pt < MIN_VISIBLE_FONT_PT:
        return False
    try:
        rgb = font.color.rgb if font.color is not None and font.color.type is not None else None
    except (AttributeError, ValueError):
        rgb = None
    if rgb is not None and str(rgb).upper() in ("FFFFFF", "FEFEFE", "FDFDFD", "FCFCFC"):
        return False
    return True


def _paragraph_text(paragraph: Paragraph) -> tuple[str, int]:
    """Visible text of a paragraph and the number of hidden characters (AI-8)."""
    from docx.text.hyperlink import Hyperlink
    from docx.text.run import Run

    parts: list[str] = []
    hidden = 0
    for item in paragraph.iter_inner_content():
        runs = item.runs if isinstance(item, Hyperlink) else [item] if isinstance(item, Run) else []
        for run in runs:
            if _run_visible(run):
                parts.append(run.text)
            else:
                hidden += len(run.text.strip())
    return "".join(parts), hidden


def extract_docx(file_bytes: bytes) -> DocxText:
    """Visible text of a DOCX in document order, including tables (G-21, AI-8).

    Resumes often put experience or skills in tables; reading only paragraphs
    silently dropped them. Hidden runs are removed.
    """
    doc = Document(io.BytesIO(file_bytes))
    lines: list[str] = []
    hidden = 0
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text, h = _paragraph_text(Paragraph(child, doc))
            lines.append(text)
            hidden += h
        elif tag == "tbl":
            table_lines, h = _table_lines(Table(child, doc))
            lines.extend(table_lines)
            hidden += h
    return DocxText(text="\n".join(lines), hidden_chars=hidden)


def extract_text_from_docx(file_bytes: bytes) -> str:
    """Extract visible text from a DOCX (see extract_docx)."""
    return extract_docx(file_bytes).text


def _alnum(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum())


def is_unreadable(text: str, *, pages: int = 0, pages_with_images: int = 0) -> bool:
    """True when the document has no usable text layer (G-21).

    A short but real resume is NOT unreadable: only near-empty text, or a PDF
    whose image pages carry negligible text (a scan), qualifies.
    """
    total = _alnum(text)
    if total < MIN_ALNUM_CHARS:
        return True
    if pages and pages_with_images and pages_with_images >= pages / 2:
        return total / pages < MIN_ALNUM_PER_IMAGE_PAGE
    return False
