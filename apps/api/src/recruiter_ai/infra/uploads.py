"""Resume upload validation shared by every upload path (G-13).

- Size is enforced while reading, so an oversized upload is never fully
  buffered in memory.
- The type is decided by the file's bytes (magic number), not only by its
  name: a PDF must start with "%PDF-"; a DOCX must be a ZIP containing
  "word/document.xml". The extension must agree with the content.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass

from fastapi import UploadFile

from recruiter_ai.domain.repositories import DomainError

MAX_RESUME_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_BULK_FILES = 200
_CHUNK = 64 * 1024
MAX_ZIP_ENTRIES = 5_000  # a Word file has dozens

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class UploadRejected(DomainError):
    """A resume upload that must not be stored or processed."""


@dataclass(frozen=True)
class ValidatedResume:
    content: bytes
    mime_type: str
    filename: str


def sniff_resume_type(content: bytes) -> str | None:
    """Return the MIME type implied by the bytes, or None if not a PDF/DOCX."""
    if content.startswith(b"%PDF-"):
        return PDF_MIME
    if content.startswith(b"PK\x03\x04"):
        # Counted before zipfile makes an object for each one (F2).
        if content.count(b"PK\x01\x02") > MAX_ZIP_ENTRIES:
            return None
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if "word/document.xml" in archive.namelist():
                    return DOCX_MIME
        except zipfile.BadZipFile:
            return None
    return None


def _declared_type(filename: str) -> str | None:
    lowered = filename.lower()
    if lowered.endswith(".pdf"):
        return PDF_MIME
    if lowered.endswith(".docx"):
        return DOCX_MIME
    return None


def validate_resume_bytes(content: bytes, filename: str, *, max_bytes: int = MAX_RESUME_BYTES) -> ValidatedResume:
    if len(content) == 0:
        raise UploadRejected("empty_file", "The resume file is empty.", 422)
    if len(content) > max_bytes:
        raise UploadRejected("file_too_large", f"Resume must be {max_bytes // (1024 * 1024)} MB or smaller.", 413)
    declared = _declared_type(filename)
    if declared is None:
        raise UploadRejected("invalid_file_type", "Only PDF and DOCX files are accepted.", 422)
    actual = sniff_resume_type(content)
    if actual != declared:
        raise UploadRejected(
            "invalid_file_content",
            "The file's contents do not match a PDF or DOCX document.",
            422,
        )
    return ValidatedResume(content=content, mime_type=actual, filename=filename)


async def read_resume_upload(upload: UploadFile, *, max_bytes: int = MAX_RESUME_BYTES) -> ValidatedResume:
    """Read an upload with a hard size cap, then validate its type by content."""
    buffer = bytearray()
    while True:
        chunk = await upload.read(_CHUNK)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise UploadRejected(
                "file_too_large", f"Resume must be {max_bytes // (1024 * 1024)} MB or smaller.", 413
            )
    return validate_resume_bytes(bytes(buffer), upload.filename or "", max_bytes=max_bytes)
