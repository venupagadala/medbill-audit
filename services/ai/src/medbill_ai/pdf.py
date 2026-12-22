"""Read a PDF into lines of positioned words, keeping only text a reader can see.

Files are handled in a child process, so that a slow or memory-hungry one can be
stopped, and so that the parser's own warnings never reach our logs.

Known limits: text covered by a shape or a picture painted over it, or cut off by a
clipping path, is still read, so a hidden line inside a charge table would be read.
"""

import io
import json
import resource
import subprocess  # noqa: S404
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 10
MAX_WORDS = 6000
MAX_CHARS = 60_000
MAX_WORD_CHARS = 100  # Masking patterns slow down badly on enormous words.
TIMEOUT_SECONDS = 60.0  # The production machine has a tenth of a CPU.
MAX_CHILD_MEMORY = 384 * 1024 * 1024
SAME_LINE_POINTS = 3
MIN_TEXT_POINTS = 4  # Smaller print cannot be read.
MIN_ALPHA = 26  # Of 255: about a tenth.
NEAR_WHITE = 0.92  # Text this light cannot be read on a white page.
_INVISIBLE_MODES = (3, 7)  # PDF text render modes that paint nothing.

# Stands for a character that a font maps to a control code or half of a surrogate pair.
UNREADABLE = "\ufffd"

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


class ReaderKilled(Exception):
    """A signal ended the child, for example because memory ran out. The file may be fine."""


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


def run_limited(module: str, data: bytes, timeout: float) -> Any:
    """Run `module` as a script on `data`, within the limits, and return its JSON."""
    if len(data) > MAX_BYTES:
        raise DocumentError("file_too_large")
    try:
        # An empty environment keeps the parser from using our settings by accident. It is no
        # barrier: on Linux, code running in the child could read this process's environment.
        child = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-m", module],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env={},
            check=True,
        )
    except subprocess.TimeoutExpired:
        raise DocumentError("too_slow") from None
    except subprocess.CalledProcessError as error:
        if error.returncode < 0:
            raise ReaderKilled from None
        raise DocumentError("unreadable") from None
    result = json.loads(child.stdout)
    if "error" in result:
        raise DocumentError(result["error"])
    return result


def child_main(work: Callable[[list[Line]], object]) -> None:
    """The child's side of `run_limited`."""
    if sys.platform == "linux":  # macOS does not enforce an address space limit.
        resource.setrlimit(resource.RLIMIT_AS, (MAX_CHILD_MEMORY, MAX_CHILD_MEMORY))
    try:
        result = work(parse(sys.stdin.buffer.read()))
    except DocumentError as error:
        result = {"error": error.code}
    except Exception:  # The parser raises many types; their messages can quote the file.
        result = {"error": "unreadable"}
    json.dump(result, sys.stdout)


def _hidden_origins(document: Any, number: int) -> set[tuple[int, int]]:
    """Where characters start that are painted invisibly or see-through."""
    import pypdfium2.raw as raw

    page = document[number]
    text = page.get_textpage()
    left, bottom, right, top = page.get_mediabox()
    rotation = page.get_rotation()
    origins: set[tuple[int, int]] = set()
    x, y = raw.c_double(), raw.c_double()
    channels = [raw.c_uint() for _ in range(4)]
    for index in range(text.count_chars()):
        item = raw.FPDFText_GetTextObject(text, index)
        if not item:
            continue
        mode = raw.FPDFTextObj_GetTextRenderMode(item)
        stroked = mode in (1, 5)
        colour = raw.FPDFPageObj_GetStrokeColor if stroked else raw.FPDFPageObj_GetFillColor
        see_through = bool(colour(item, *channels)) and channels[3].value < MIN_ALPHA
        if mode in _INVISIBLE_MODES or see_through:
            raw.FPDFText_GetCharOrigin(text, index, x, y)
            # The same turn that the word reader applies to a rotated page.
            u, v = {
                90: (y.value - bottom, right - x.value),
                180: (right - x.value, top - y.value),
                270: (top - y.value, x.value - left),
            }.get(rotation, (x.value - left, y.value - bottom))
            origins.add((round(u), round(v)))
    return origins


def _is_white(colour: object) -> bool:
    values = colour if isinstance(colour, (tuple, list)) else (colour,)
    if len(values) == 4:  # CMYK
        return all(v <= 1 - NEAR_WHITE for v in values)
    return bool(values) and all(isinstance(v, (int, float)) and v >= NEAR_WHITE for v in values)


def _visible(page: Any, hidden: set[tuple[int, int]]) -> Callable[[dict[str, Any]], bool]:
    """A test for characters that a reader of the page could see."""
    left, top, right, bottom = page.cropbox
    dark = [r for r in page.rects if r.get("fill") and not _is_white(r.get("non_stroking_color"))]

    def visible(item: dict[str, Any]) -> bool:
        if item["object_type"] != "char":
            return True
        x = (item["x0"] + item["x1"]) / 2
        y = (item["top"] + item["bottom"]) / 2
        if not (left <= x <= right and top <= y <= bottom) or item["size"] < MIN_TEXT_POINTS:
            return False
        e, f = item["matrix"][4], item["matrix"][5]
        if (round(e), round(f)) in hidden:
            return False
        # White text shows only on a filled background.
        return not _is_white(item.get("non_stroking_color")) or any(
            r["x0"] <= x <= r["x1"] and r["top"] <= y <= r["bottom"] for r in dark
        )

    return visible


def _clean(text: str) -> str:
    """Text that can be stored: a database refuses U+0000, and JSON a lone surrogate."""
    return "".join(UNREADABLE if unicodedata.category(c) in ("Cc", "Cs") else c for c in text)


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


def parse(data: bytes) -> list[Line]:
    """The lines of every page, top to bottom. Call it only inside the limits."""
    import pdfplumber
    import pypdfium2

    lines: list[Line] = []
    words_seen = chars_seen = 0
    with pdfplumber.open(io.BytesIO(data)) as document:
        if len(document.pages) > MAX_PAGES:
            raise DocumentError("too_many_pages")
        layers = pypdfium2.PdfDocument(data)
        for number, page in enumerate(document.pages, start=1):
            shown = page.filter(_visible(page, _hidden_origins(layers, number - 1)))
            words = [
                Word(_clean(w["text"]), w["x0"], w["top"], w["x1"], w["bottom"])
                for w in shown.extract_words()
            ]
            words_seen += len(words)
            chars_seen += sum(len(word.text) for word in words)
            longest = max((len(word.text) for word in words), default=0)
            if words_seen > MAX_WORDS or chars_seen > MAX_CHARS or longest > MAX_WORD_CHARS:
                raise DocumentError("too_much_text")
            lines += [Line(number, tuple(members)) for _, members in _group(number, words)]
            page.close()
    if not lines:
        raise DocumentError("no_text")
    return lines
