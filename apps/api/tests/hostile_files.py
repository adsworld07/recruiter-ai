"""Files built to hurt whoever opens them. Synthetic; no real document is involved."""

from __future__ import annotations

import io
import zipfile
import zlib

from tests.safety_support import RESUME_LINES, docx_bytes

MB = 1024 * 1024


def pdf(page_streams: list[bytes], *, pages: int | None = None, encrypt: bool = False) -> bytes:
    """A small valid PDF. `pages` repeats the first content stream that many times."""
    n = pages or len(page_streams)
    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    first_stream = len(objs) + 1
    for s in page_streams:
        z = zlib.compress(s, 9)
        objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream")
    first_page = len(objs) + 1
    for i in range(n):
        ref = first_stream + (i if pages is None else 0)
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % ref)
    objs[1] = b"<< /Type /Pages /Count %d /Kids [" % n + b" ".join(b"%d 0 R" % (first_page + i) for i in range(n)) + b"] >>"
    trailer = b""
    if encrypt:
        objs.append(b"<< /Filter /Standard /V 1 /R 2 /O <" + b"11" * 32 + b"> /U <" + b"22" * 32 + b"> /P -44 >>")
        trailer = b" /Encrypt %d 0 R /ID [<" % len(objs) + b"33" * 16 + b"> <" + b"33" * 16 + b">]"
    out = io.BytesIO(b"%PDF-1.4\n")
    out.seek(0, 2)
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R" % (len(objs) + 1) + trailer + b" >>\nstartxref\n%d\n%%%%EOF" % xref)
    return out.getvalue()


def text_page(lines: list[str]) -> bytes:
    body = "".join(f"({line}) Tj 0 -14 Td " for line in lines)
    return f"BT /F1 11 Tf 40 740 Td {body}ET".encode()


def good_pdf() -> bytes:
    return pdf([text_page(RESUME_LINES)])


def many_pages(n: int = 400) -> bytes:
    return pdf([text_page(RESUME_LINES)], pages=n)


def slow_pdf(chars: int = 400_000) -> bytes:
    """One page that draws hundreds of thousands of characters: a few KB, minutes of work."""
    return pdf([text_page(RESUME_LINES) + b" BT /F1 5 Tf 10 10 Td " + b"(abcdefghij) Tj " * (chars // 10) + b"ET"])


def pdf_bomb(mb: int = 1500) -> bytes:
    """A page whose content is `mb` MB of spaces once opened."""
    c = zlib.compressobj(9)
    z = b"".join([*(c.compress(b" " * MB) for _ in range(mb)), c.flush()])
    good = pdf([text_page(RESUME_LINES)])
    stream = zlib.compress(text_page(RESUME_LINES), 9)
    start = good.index(b"4 0 obj")
    end = good.index(b"endobj", start)
    assert stream in good[start:end]
    return good[:start] + b"4 0 obj\n<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(z) + z + b"\nendstream\n" + good[end:]


def docx_bomb(mb: int = 300) -> bytes:
    """A normal Word file with one more part that is `mb` MB once unzipped."""
    buf = io.BytesIO(docx_bytes(RESUME_LINES))
    with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        with z.open("word/media/image1.png", "w", force_zip64=True) as part:
            for _ in range(mb):
                part.write(b"\0" * MB)
    return buf.getvalue()


def docx_xml_bomb(mb: int = 40) -> bytes:
    """The document itself is huge once unzipped."""
    src = zipfile.ZipFile(io.BytesIO(docx_bytes(RESUME_LINES)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                data = data.replace(b"<w:body>", b"<w:body>" + b"<w:p><w:r><w:t>aaaaaaaaaaaaaaaa</w:t></w:r></w:p>" * (mb * MB // 49))
            z.writestr(name, data)
    return buf.getvalue()


def many_entries(n: int = 120_000) -> bytes:
    buf = io.BytesIO(docx_bytes(RESUME_LINES))
    with zipfile.ZipFile(buf, "a") as z:
        for i in range(n):
            z.writestr(f"{i:x}", b"")
    return buf.getvalue()


def locked_pdf() -> bytes:
    return pdf([text_page(RESUME_LINES)], encrypt=True)


def damaged_pdf() -> bytes:
    return b"%PDF-1.7\n" + b"\x00\xff garbage " * 500
