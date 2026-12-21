"""Remove personal details from a bill before any of it leaves the process.

Two passes: values that follow a field label, and patterns that identify a
person wherever they appear. Masked names and numbers are then removed from
every other place they occur. This is a safety net, not a guarantee: a name
with no label and no address under it is not found.
"""

import re
from dataclasses import dataclass, replace

from medbill_ai.pdf import Line, Word

SEGMENT_GAP = 10  # Points of space that separate two table cells or columns.
BELOW_POINTS = 30
COLUMN_SLACK = 40
POINTS_PER_CHARACTER = 4.5


def _label(kind: str, strong: str, weak: str = "") -> str:
    """A strong label needs no colon. A weak one needs one, unless it is the whole cell."""
    options = [rf"(?:{strong})(?!\w)[ \t]*[:#]?"] if strong else []
    if weak:
        options.append(rf"(?:{weak})[ \t]*[:#]|^(?:{weak})[ \t]*$")
    return f"(?P<{kind}>{'|'.join(options)})"


_NUMBER = r"[ \t]*(?:number|num\b|no\b\.?|#|id\b)"
LABELS = re.compile(
    r"(?<![\w-])(?:"
    + "|".join(
        [
            _label(
                "ID",
                rf"(?:member|subscriber|policy|group|patient|insurance){_NUMBER}|mrn|ssn"
                rf"|medical record(?:{_NUMBER})?|social security(?:{_NUMBER})?",
            ),
            _label("DOB", r"date of birth|birth[ \t]?date|d\.?o\.?b\.?", "born"),
            _label("ACCOUNT", rf"(?:account|acct\.?){_NUMBER}", r"account|acct\.?"),
            _label("CLAIM", rf"claim{_NUMBER}", "claim"),
            _label(
                "ADDRESS",
                r"(?:patient|mailing|home|billing|street)[ \t]address",
                "address",
            ),
            _label(
                "NAME",
                r"(?:patient|member|guarantor|subscriber|insured)(?:'s)?[ \t]name"
                r"|responsible party|bill to",
                r"patient|guarantor|subscriber|insured|member|policy[ \t]?holder|beneficiary"
                r"|dependent|attention|(?<![^\n])name",
            ),
        ]
    )
    + ")",
    re.IGNORECASE,
)

_STREET = (
    r"\b\d{1,6}[ \t]+(?:[\w'.-]+[ \t]+){0,4}?(?:street|st|avenue|ave|road|rd|boulevard|blvd"
    r"|lane|ln|drive|dr|court|(?-i:Ct)|way|place|pl|terrace|circle|cir|highway|hwy|parkway|pkwy"
    r"|trail)\b\.?(?:,?[ \t]*(?:apt|unit|suite|ste|#)\.?[ \t]*[\w-]+)?"
    r"|\bp\.?[ \t]?o\.?[ \t]box[ \t]+\d+"
)
_CITY = (
    r"(?:[A-Za-z][A-Za-z.'-]*[ \t]){0,3}[A-Za-z][A-Za-z.'-]*,[ \t]*[A-Z]{2}[ \t]+\d{5}(?:-\d{4})?\b"
)
PATTERNS = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE", re.compile(r"(?<![\w$])(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]\d{4}\b")),
    ("ADDRESS", re.compile(_STREET, re.IGNORECASE)),
    ("ADDRESS", re.compile(_CITY)),
    ("ADDRESS", re.compile(r"\b(?:apt|unit|suite|ste)\b\.?[ \t]*#?\d+\w?", re.IGNORECASE)),
    ("NAME", re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.[ \t]+[A-Z][\w'-]+(?:[ \t]+[A-Z][\w'-]+)*")),
    ("NAME", re.compile(r"(?<=\bDear )[^,:]+")),
    # Service dates are recent, so a date this old is taken to be a birth date.
    (
        "DOB",
        re.compile(r"\b(?:\d{1,2}[/-]\d{1,2}[/-](?:19\d\d|200\d)|(?:19\d\d|200\d)-\d\d-\d\d)\b"),
    ),
    # Any long run of digits that is not an amount of money.
    (
        "ID",
        re.compile(
            r"(?<![\w$,.-])(?!(?:\d{4}-\d\d-\d\d|\d\d?-\d\d?-\d{4})(?![\w-]))(?=[A-Za-z-]*(?:\d-?){6})[A-Za-z0-9-]+(?![\w,]|\.\d)"
        ),
    ),
]

# Words that stay even when they are also part of a name.
_COMMON = frozenset(
    "amount bill charge charges center clinic code date description emergency health hospital "
    "medical patient plan provider service statement the time total visit".split()
)
_ORGANISATION = re.compile(r"hospital|medical|clinic|health|center|centre", re.IGNORECASE)


@dataclass
class _Cell:
    """A run of words with no wide gap: one table cell or column entry."""

    line: int
    words: list[Word]

    def __post_init__(self) -> None:
        self.text = " ".join(word.text for word in self.words)
        self.masks: list[tuple[int, int, str]] = []

    @property
    def x0(self) -> float:
        return self.words[0].x0

    @property
    def y0(self) -> float:
        return self.words[0].y0

    def mask(self, start: int, end: int, kind: str) -> None:
        if self.text[start:end].strip():
            self.masks.append((start, end, kind))


class MaskedText:
    """A bill with personal details removed. Only `mask` can create one."""

    def __init__(self, lines: list[Line], restorable: dict[str, str], _key: object) -> None:
        if _key is not _KEY:
            raise TypeError("MaskedText comes only from mask()")
        self.lines = lines
        # Account and claim numbers, kept here so code can put them in the output.
        self.restorable = restorable

    def numbered(self) -> str:
        """The text sent to the model: numbered lines that keep the column layout."""
        rows = []
        for number, line in enumerate(self.lines, start=1):
            row = ""
            for word in line.words:
                column = round(word.x0 / POINTS_PER_CHARACTER)
                row += " " * max(column - len(row), 1 if row else 0) + word.text
            rows.append(f"{number}|{row}")
        return "\n".join(rows)

    def __repr__(self) -> str:
        return f"MaskedText({len(self.lines)} lines)"


_KEY = object()


def _cells(number: int, line: Line) -> list[_Cell]:
    groups: list[list[Word]] = []
    for word in line.words:
        if not groups or word.x0 - groups[-1][-1].x1 > SEGMENT_GAP:
            groups.append([])
        groups[-1].append(word)
    return [_Cell(number, group) for group in groups]


def _fits(kind: str, text: str) -> bool:
    """Whether a neighbouring cell can be the value of a label of this kind."""
    if LABELS.search(text) or ":" in text or "$" in text:
        return False
    if kind == "NAME":
        return not any(c.isdigit() for c in text)
    if kind == "ADDRESS":
        return True
    return any(c.isdigit() for c in text)


def _below(rows: list[list[_Cell]], cell: _Cell) -> list[_Cell]:
    """Cells under `cell`, on the nearest line that has any in its column."""
    for row in rows[cell.line + 1 :]:
        near = [other for other in row if 0 < other.y0 - cell.y0 <= BELOW_POINTS]
        if not near:
            break
        if under := [other for other in near if abs(other.x0 - cell.x0) <= COLUMN_SLACK]:
            return under
    return []


def _mask_labelled(rows: list[list[_Cell]]) -> None:
    for row in rows:
        for position, cell in enumerate(row):
            found = list(LABELS.finditer(cell.text))
            for index, label in enumerate(found):
                kind = str(label.lastgroup)
                end = found[index + 1].start() if index + 1 < len(found) else len(cell.text)
                if cell.text[label.end() : end].strip(" :#-"):
                    cell.mask(label.end(), end, kind)
                    continue
                # The value is in the cell to the right or on the line below.
                # Both are masked: hiding too much is the safer mistake.
                for other in row[position + 1 : position + 2] + _below(rows, cell):
                    if _fits(kind, other.text):
                        other.mask(0, len(other.text), kind)


def _mask_patterns(rows: list[list[_Cell]]) -> None:
    for row in rows:
        for cell in row:
            for kind, pattern in PATTERNS:
                for match in pattern.finditer(cell.text):
                    cell.mask(match.start(), match.end(), kind)


def _mask_names_over_addresses(rows: list[list[_Cell]]) -> None:
    """An unlabelled mailing block: the line above a street address is a name."""
    for row in rows:
        for cell in row:
            # Only a line that starts with an address, not a description that mentions one.
            is_address = any(
                kind == "ADDRESS" and start == 0
                for under in _below(rows, cell)
                for start, _, kind in under.masks
            )
            if (
                is_address
                and not cell.masks
                and _fits("NAME", cell.text)
                and not _ORGANISATION.search(cell.text)
            ):
                cell.mask(0, len(cell.text), "NAME")


def _bare(word: str) -> str:
    return word.strip(".,;:()'\"").casefold()


def mask(lines: list[Line]) -> MaskedText:
    rows = [_cells(number, line) for number, line in enumerate(lines)]
    _mask_labelled(rows)
    _mask_patterns(rows)
    _mask_names_over_addresses(rows)

    tokens: dict[str, str] = {}  # Real value to placeholder, for account and claim numbers.
    repeats: dict[str, str] = {}  # A masked word to its placeholder, wherever else it occurs.

    def placeholder(kind: str, value: str) -> str:
        if kind not in ("ACCOUNT", "CLAIM"):
            return f"[{kind}]"
        if value not in tokens:
            tokens[value] = f"[{kind}_{len(tokens) + 1}]"
        return tokens[value]

    masked: list[list[list[tuple[Word, str]]]] = []
    for row in rows:
        new_row = []
        for cell in row:
            texts = [word.text for word in cell.words]
            starts = [0]
            for text in texts[:-1]:
                starts.append(starts[-1] + len(text) + 1)
            # Longest first, so that a label's whole value wins over a pattern inside it.
            for start, end, kind in sorted(cell.masks, key=lambda m: m[0] - m[1]):
                hit = [
                    i
                    for i, word in enumerate(cell.words)
                    if starts[i] < end
                    and starts[i] + len(word.text) > start
                    and texts[i] == word.text
                ]
                if not hit:
                    continue
                first = hit[0]
                kept = cell.words[first].text[: max(start - starts[first], 0)]
                value = " ".join(cell.words[i].text for i in hit)[len(kept) :].strip(" :#-")
                token = placeholder(kind, value)
                for i in hit:
                    texts[i] = ""
                texts[first] = kept + token
                for part in value.split():
                    bare = _bare(part)
                    is_name = kind == "NAME" and len(bare) >= 3 and bare.isalpha()
                    is_number = kind != "NAME" and len(bare) >= 5 and any(map(str.isdigit, bare))
                    if (is_name or is_number) and bare not in _COMMON:
                        repeats[bare] = token
            new_row.append(list(zip(cell.words, texts, strict=True)))
        masked.append(new_row)

    result = []
    for line, new_row in zip(lines, masked, strict=True):
        words = [
            replace(word, text=repeats.get(_bare(text), text))
            for cell in new_row
            for word, text in cell
            if text
        ]
        result.append(replace(line, words=tuple(words)))
    return MaskedText(result, {token: value for value, token in tokens.items()}, _KEY)
