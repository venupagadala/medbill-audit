"""Read a PDF into lines of positioned words.

Parsing runs in a child process, so that a slow or memory-hungry file can be
stopped, and so that the parser's own warnings never reach our logs. The child
is this module run as a script: PDF bytes on standard input, JSON on output.
"""

import io
import json
import resource
import subprocess  # noqa: S404
import sys
from dataclasses import dataclass

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 10
MAX_WORDS = 6000
MAX_CHARS = 60_000
MAX_WORD_CHARS = 100  # Masking patterns slow down badly on enormous words.
TIMEOUT_SECONDS = 60.0  # The production machine has a tenth of a CPU.
MAX_CHILD_MEMORY = 384 * 1024 * 1024
SAME_LINE_POINTS = 3

MESSAGES = {
    "file_too_large": "The file is larger than 5 MB.",
    "too_many_pages": f"The file has more than {MAX_PAGES} pages.",
    "too_much_text": "The file has more text than a bill should.",
    "too_slow": "The file took too long to read.",
    "no_text": "The file has no readable text. Scanned pages are not supported yet.",
    "unreadable": "The file could not be read as a PDF.",
}


class DocumentError(Exception):
    """A file that is refused. The message is safe to show to the user."""

    def __init__(self, code: str) -> None:
        super().__init__(MESSAGES[code])
        self.code = code


@dataclass(frozen=True)
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class Line:
    page: int
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)


def read_pdf(data: bytes, *, timeout: float = TIMEOUT_SECONDS) -> list[Line]:
    """Return the lines of every page, top to bottom."""
    if len(data) > MAX_BYTES:
        raise DocumentError("file_too_large")
    try:
        # An empty environment keeps the model key away from the parser.
        child = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-m", "medbill_ai.pdf"],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env={},
            check=True,
        )
    except subprocess.TimeoutExpired:
        raise DocumentError("too_slow") from None
    except subprocess.CalledProcessError:
        raise DocumentError("unreadable") from None
    result = json.loads(child.stdout)
    if "error" in result:
        raise DocumentError(result["error"])
    return [Line(page, tuple(Word(*word) for word in words)) for page, words in result["lines"]]


def _group(page: int, words: list[Word]) -> list[tuple[int, list[Word]]]:
    lines: list[tuple[int, list[Word]]] = []
    top = 0.0
    for word in sorted(words, key=lambda w: (w.y0, w.x0)):
        if not lines or word.y0 - top > SAME_LINE_POINTS:
            lines.append((page, []))
            top = word.y0
        lines[-1][1].append(word)
    for _, members in lines:
        members.sort(key=lambda w: w.x0)
    return lines


def _parse(data: bytes) -> dict[str, object]:
    import pdfplumber

    lines: list[tuple[int, list[list[object]]]] = []
    words_seen = chars_seen = 0
    with pdfplumber.open(io.BytesIO(data)) as document:
        if len(document.pages) > MAX_PAGES:
            return {"error": "too_many_pages"}
        for number, page in enumerate(document.pages, start=1):
            words = [
                Word(w["text"], w["x0"], w["top"], w["x1"], w["bottom"])
                for w in page.extract_words()
            ]
            words_seen += len(words)
            chars_seen += sum(len(word.text) for word in words)
            longest = max((len(word.text) for word in words), default=0)
            if words_seen > MAX_WORDS or chars_seen > MAX_CHARS or longest > MAX_WORD_CHARS:
                return {"error": "too_much_text"}
            lines += [
                (p, [[w.text, w.x0, w.y0, w.x1, w.y1] for w in members])
                for p, members in _group(number, words)
            ]
            page.close()
    return {"lines": lines} if lines else {"error": "no_text"}


def _main() -> None:
    if sys.platform == "linux":  # macOS does not enforce an address space limit.
        resource.setrlimit(resource.RLIMIT_AS, (MAX_CHILD_MEMORY, MAX_CHILD_MEMORY))
    try:
        result = _parse(sys.stdin.buffer.read())
    except Exception:  # The parser raises many types; their messages can quote the file.
        result = {"error": "unreadable"}
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    _main()
