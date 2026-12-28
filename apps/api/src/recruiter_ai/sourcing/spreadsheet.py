"""D31: read the spreadsheets recruiters actually have, without new dependencies.

- CSV (any delimiter Sniffer recognises), as before.
- Excel .xlsx: a zip of XML; the first worksheet is read (shared strings,
  inline strings and numbers). Formulas are read as their cached value.
- Naukri Resdex's ".xls" export, which is usually an HTML table with an .xls
  name: the first table with a header row is read.
- A real binary .xls (Excel 97-2003) is refused with a plain instruction,
  rather than guessed at.

`detect_source` names the export when its columns say where it came from, so
the preview can say "Looks like a Naukri Resdex export".
"""

from __future__ import annotations

import io
import re
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

MAX_SPREADSHEET_BYTES = 5 * 1024 * 1024
# Unzipped, an .xlsx is many times larger than the file; cap what we inflate.
MAX_INFLATED_BYTES = 40 * 1024 * 1024

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

OLD_EXCEL_MESSAGE = (
    "This is an older Excel file (.xls). Open it in Excel or Google Sheets and save it as .xlsx or CSV, then try again."
)

SOURCES: dict[str, str] = {
    "naukri": "a Naukri Resdex export",
    "linkedin_recruiter": "a LinkedIn Recruiter export",
    "greenhouse": "a Greenhouse export",
    "indeed": "an Indeed export",
}


def kind_of(data: bytes) -> str:
    """'xlsx' | 'html' | 'ole' | 'text', decided by content, not by the name."""
    if data[:4] == b"PK\x03\x04":
        return "xlsx"
    if data[:8] == _OLE_MAGIC:
        return "ole"
    head = data[:2048].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith(b"<") and (b"<table" in data[:200_000].lower() or b"<html" in head[:200]):
        return "html"
    return "text"


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx(data: bytes) -> list[list[str]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("The Excel file is damaged or not really an Excel file.") from exc
    if sum(i.file_size for i in zf.infolist()) > MAX_INFLATED_BYTES:
        raise ValueError("The Excel file is too large once opened. Save it as CSV or split it, then try again.")
    names = set(zf.namelist())
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", _NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")))
    sheet = _first_sheet(zf, names)
    if sheet is None:
        raise ValueError("The Excel file has no worksheet.")
    root = ET.fromstring(zf.read(sheet))
    rows: list[list[str]] = []
    for row in root.iter(f"{{{_NS['m']}}}row"):
        values: dict[int, str] = {}
        for cell in row.findall("m:c", _NS):
            idx = _col_index(cell.get("r", ""))
            kind = cell.get("t")
            if kind == "inlineStr":
                text = "".join(t.text or "" for t in cell.iter(f"{{{_NS['m']}}}t"))
            else:
                v = cell.find("m:v", _NS)
                text = v.text if v is not None and v.text is not None else ""
                if kind == "s" and text.strip().isdigit() and int(text) < len(shared):
                    text = shared[int(text)]
                elif kind == "b":
                    text = "TRUE" if text == "1" else "FALSE"
                elif kind is None and re.fullmatch(r"-?\d+\.0+", text):
                    text = text.split(".")[0]
            values[idx if idx >= 0 else len(values)] = text.strip()
        if values:
            # An empty row isn't in the file at all; keep its place, so row numbers match.
            number = row.get("r") or ""
            if number.isdigit() and len(rows) < int(number) - 1 <= len(rows) + 1000:
                rows += [[] for _ in range(int(number) - 1 - len(rows))]
            width = max(values) + 1
            rows.append([values.get(i, "") for i in range(width)])
    return rows


def _first_sheet(zf: zipfile.ZipFile, names: set[str]) -> str | None:
    try:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        first = wb.find("m:sheets/m:sheet", _NS)
        rid = first.get(f"{{{_REL_NS}}}id") if first is not None else None
        for rel in rels:
            if rel.get("Id") == rid:
                target = rel.get("Target", "").lstrip("/")
                path = target if target.startswith("xl/") else f"xl/{target}"
                if path in names:
                    return path
    except (KeyError, ET.ParseError):
        pass
    sheets = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    return sheets[0] if sheets else None


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
            if self._depth == 1:
                self.tables.append([])
        elif self._depth == 1 and tag == "tr":
            self._row = []
        elif self._depth == 1 and tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append("\n")

    def handle_endtag(self, tag):
        if tag == "table":
            self._depth = max(0, self._depth - 1)
        elif self._depth == 1 and tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"[ \t\r\f\v]+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif self._depth == 1 and tag == "tr" and self._row is not None:
            if any(self._row):
                self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def read_html_table(text: str) -> list[list[str]]:
    parser = _TableParser()
    parser.feed(text)
    for table in parser.tables:
        if len(table) >= 1 and sum(1 for c in table[0] if c) >= 2:
            return table
    raise ValueError("No table with a header row was found in the file.")


def detect_source(headers: list[str]) -> str | None:
    h = {re.sub(r"[\s_.:]+", " ", x.strip().lower()).strip() for x in headers}

    def hits(*names: str) -> int:
        return sum(1 for n in names if n in h)

    if hits("candidate id", "application id") and hits("job", "stage", "source", "recruiter", "coordinator", "job name"):
        return "greenhouse"
    if hits("resume headline", "key skills", "current designation", "total experience", "notice period",
            "email id", "mobile no", "preferred location", "annual salary", "ctc") >= 2:
        return "naukri"
    if "headline" in h and hits("profile url", "public profile url", "linkedin profile url", "linkedin url",
                                "active project", "project", "recruiter project") >= 1:
        return "linkedin_recruiter"
    if hits("candidate location", "relevant experience", "date applied", "candidate status", "qualifications") >= 2:
        return "indeed"
    return None
