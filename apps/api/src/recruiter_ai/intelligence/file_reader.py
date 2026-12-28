"""Opens files people send us somewhere they can do no harm (CTO review F2).

A resume is a file from a stranger. A few KB can ask for gigabytes of memory or
an hour of work, and it used to be opened inside the worker, so one bad file
stopped every reading. Each file is now opened in its own process with a limit
on time, memory, pages and unpacked size. Whatever happens to that process, the
worker carries on and the candidate is put on hold with a reason.

The processes are copies of one that has the readers loaded already
(`forkserver`), so opening an ordinary file costs a few milliseconds more, not
a new Python. The answer comes back as JSON, never as a pickle: the process that
opened the file is not trusted.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import multiprocessing
import signal
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

AT_ONCE = 2  # files open at the same time in one service
WALL_SECONDS = 60
CPU_SECONDS = 30
MEMORY_BYTES = 200 * 1024 * 1024  # on top of what the loaded readers use
MAX_PAGES = 50
MAX_TEXT_CHARS = 200_000
MAX_UNPACKED_BYTES = 60 * 1024 * 1024
MAX_XML_BYTES = 10 * 1024 * 1024
MAX_PARTS = 2_000
_MAX_ANSWER_BYTES = 40 * 1024 * 1024

TOO_BIG = "This file unpacks to something far larger than a resume, so I stopped opening it."
TOO_LONG = f"This file has more than {MAX_PAGES} pages, so I didn't read it."
TOO_MUCH_TEXT = "This file holds far more text than a resume, so I didn't read it."
TOO_SLOW = "This file took too long to open, so I stopped."
LOCKED = "This file is protected with a password, so I couldn't open it."
DAMAGED = "This file is damaged and couldn't be opened."


class FileHeld(Exception):
    """The file can't be read. `reason` is a sentence for the recruiter."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ResumeText:
    text: str
    pages: int = 0
    pages_with_images: int = 0
    hidden_chars: int = 0


# ── In the child process ─────────────────────────────────────────────────


def check_word_file(content: bytes) -> None:
    """Refuse a Word file by what it says it unpacks to. zipfile never reads more
    than a part declares, so a false declaration can't get past this."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            parts = z.infolist()
    except (zipfile.BadZipFile, ValueError, EOFError):
        raise FileHeld(DAMAGED) from None
    if (len(parts) > MAX_PARTS or sum(p.file_size for p in parts) > MAX_UNPACKED_BYTES
            or any(p.file_size > MAX_XML_BYTES for p in parts if p.filename.endswith((".xml", ".rels")))):
        raise FileHeld(TOO_BIG)


def _resume(content: bytes, mime: str) -> dict[str, Any]:
    from recruiter_ai.intelligence.resume import extract_docx, extract_pdf

    if mime == "application/pdf":
        pdf = extract_pdf(content, max_pages=MAX_PAGES)
        if pdf.pages > MAX_PAGES:
            raise FileHeld(TOO_LONG)
        out = {"text": pdf.text, "pages": pdf.pages, "pages_with_images": pdf.pages_with_images, "hidden_chars": pdf.hidden_chars}
    else:
        check_word_file(content)
        docx = extract_docx(content)
        out = {"text": docx.text, "hidden_chars": docx.hidden_chars}
    if len(out["text"]) > MAX_TEXT_CHARS:
        raise FileHeld(TOO_MUCH_TEXT)
    return out


def _word_preview(content: bytes, _: str) -> str:
    from recruiter_ai.intelligence.docx_preview import convert_docx_to_html

    check_word_file(content)
    return convert_docx_to_html(content)


def _spreadsheet(content: bytes, _: str) -> dict[str, Any]:
    from dataclasses import asdict

    from recruiter_ai.sourcing import csv_import

    try:
        return {"parsed": asdict(csv_import.parse(content))}
    except ValueError as exc:  # already a sentence for the recruiter
        return {"refused": str(exc)}


_JOBS = {"resume": _resume, "word_preview": _word_preview, "spreadsheet": _spreadsheet}


def _limit_myself(cpu: int, memory: int) -> None:
    import os
    import resource

    logging.disable(logging.CRITICAL)  # the readers log pieces of the file
    with open(os.devnull, "w") as nowhere:
        os.dup2(nowhere.fileno(), 2)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        with open("/proc/self/statm") as f:
            in_use = int(f.read().split()[0]) * resource.getpagesize()
        resource.setrlimit(resource.RLIMIT_AS, (in_use + memory, in_use + memory))
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")  # if the machine runs short, this goes first, not the worker
    except (OSError, ValueError):
        pass  # not Linux (a developer's Mac): time and size limits still hold


def _why(exc: BaseException) -> str:
    """The readers wrap one another's errors, in the cause or in the arguments."""
    seen: list[BaseException] = []
    queue: list[Any] = [exc]
    while queue and len(seen) < 20:
        e = queue.pop()
        if isinstance(e, BaseException) and e not in seen:
            seen.append(e)
            queue += [e.__cause__, e.__context__, *e.args]
    if any(isinstance(e, MemoryError) for e in seen):
        return TOO_BIG
    return LOCKED if any("Password" in type(e).__name__ or "Encryption" in type(e).__name__ for e in seen) else DAMAGED


def _open(conn: Any, job: str, content: bytes, arg: str, cpu: int, memory: int) -> None:
    _limit_myself(cpu, memory)
    try:
        answer: dict[str, Any] = {"ok": _JOBS[job](content, arg)}
    except FileHeld as held:
        answer = {"held": held.reason}
    except MemoryError:
        answer = {"held": TOO_BIG}
    except Exception as exc:  # noqa: BLE001 - any failure of the readers is about the file
        answer = {"held": _why(exc)}
    conn.send_bytes(json.dumps(answer).encode())
    conn.close()


# ── In the service ───────────────────────────────────────────────────────

_pool = ThreadPoolExecutor(AT_ONCE, thread_name_prefix="file-reader")
_context: Any = None
_starting = threading.Lock()


def _processes() -> Any:
    global _context
    with _starting:
        if _context is None:
            _context = multiprocessing.get_context("forkserver")
            _context.set_forkserver_preload([
                "recruiter_ai.intelligence.file_reader", "recruiter_ai.intelligence.resume", "recruiter_ai.intelligence.docx_preview",
                "recruiter_ai.sourcing.csv_import", "recruiter_ai.intelligence.file_reader_ready"])
        return _context


def _run(job: str, content: bytes, arg: str, stop: threading.Event) -> Any:
    ctx = _processes()
    for attempt in (1, 2):
        ours, theirs = ctx.Pipe(duplex=False)
        child = ctx.Process(target=_open, args=(theirs, job, content, arg, CPU_SECONDS, MEMORY_BYTES), daemon=True)
        try:
            child.start()
        except OSError as exc:  # it went before it had the file: our problem, not the file's
            theirs.close()
            ours.close()
            logger.warning("file_reader_did_not_start job=%s error=%s", job, type(exc).__name__)
            if attempt == 2:
                raise
            continue
        theirs.close()
        until = time.monotonic() + WALL_SECONDS
        raw: bytes | None = None
        try:
            while not stop.is_set() and time.monotonic() < until:
                if ours.poll(0.1):
                    raw = ours.recv_bytes(_MAX_ANSWER_BYTES)
                    break
        except (EOFError, OSError):
            pass  # it died, or said more than any answer should hold
        timed_out = raw is None and time.monotonic() >= until
        if raw is None:
            child.join(0.2)  # it may be ending by itself
        killed_here = child.is_alive()
        if killed_here:
            child.kill()  # an answer already given is safe with us
        child.join()
        code = child.exitcode
        child.close()
        ours.close()
        if stop.is_set():
            raise RuntimeError("stopped")
        if raw is not None:
            answer = json.loads(raw)
            if "held" in answer:
                raise FileHeld(answer["held"])
            return answer["ok"]
        logger.warning("file_reader_ended job=%s bytes=%s exit=%s timed_out=%s", job, len(content), code, timed_out)
        if timed_out or code == -signal.SIGXCPU:
            raise FileHeld(TOO_SLOW)
        if code == -signal.SIGKILL and not killed_here and attempt == 1:
            continue  # the machine ran short of memory; that may have been someone else's file
        raise FileHeld(TOO_BIG if code == -signal.SIGKILL else DAMAGED)
    raise AssertionError("unreachable")


async def _elsewhere(job: str, content: bytes, arg: str = "") -> Any:
    stop = threading.Event()
    try:
        return await asyncio.get_running_loop().run_in_executor(_pool, _run, job, content, arg, stop)
    except asyncio.CancelledError:
        stop.set()  # a restart doesn't wait for a slow file
        raise


async def read_resume(content: bytes, mime: str) -> ResumeText:
    """The visible text of a PDF or Word resume, or `FileHeld`."""
    return ResumeText(**await _elsewhere("resume", content, mime))


async def docx_to_html(content: bytes) -> str:
    return await _elsewhere("word_preview", content)


async def read_spreadsheet(content: bytes, filename: str = "") -> Any:
    """`csv_import.parse`, elsewhere. ValueError carries a sentence for the recruiter."""
    from recruiter_ai.sourcing.csv_import import Parsed

    answer = await _elsewhere("spreadsheet", content, filename)
    if "refused" in answer:
        raise ValueError(answer["refused"])
    return Parsed(**answer["parsed"])
