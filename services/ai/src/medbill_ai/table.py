"""Find the charge table of a document and read its cells. No cell ever leaves here.

A table is found by the shape of its rows: lines with an amount and a date or a
code, one under the other with their amounts aligned. One row alone counts only
under a heading line that names what was charged for. Cells are then known by what
they hold: a date, a time, a code, a modifier, a small whole number, an amount or
text. When that does not settle which field a column is, `question` builds what a
model may be asked: each column's number, kind and heading, and no value at all.
Totals are read by their labels.

Known limits, acceptable only while the documents are fictional:

- A question carries the words above each column, when they are short, hold no
  digits and name no person. A line of names without digits, printed over the
  columns where a heading would be, would be taken for one and sent.
- A date column about a birth that its heading does not say is about one is read
  as a service date, unless the date is years older than the others.
- Text from a payments list headed like charges, before any total and without
  "payment" in its title, is read as charges; so are line numbers, as units.
- Only English total labels and person words are recognised.
- Text under a shape or picture, clipped text and text close to the colour of a
  dark or coloured background are read like any other (see `pdf`).

Reading runs in a child process, within a time and a memory limit: this module run
as a script takes PDF bytes on standard input and writes JSON.
"""

import re
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import date, timedelta

from medbill_ai.header import Header, read_header
from medbill_ai.layout import Cell, split
from medbill_ai.mask import Identity, identity, redact
from medbill_ai.pdf import TIMEOUT_SECONDS, UNREADABLE, Line, Word, child_main, run_limited
from medbill_ai.values import (
    CODE,
    DATE,
    MODIFIER,
    MONEY,
    amounts,
    cents_of,
    clock,
    dates,
    is_day_first,
    tokens,
)

ROW_GAP = 72  # A table has ended when nothing of it follows within this many points.
LINE_PITCH = 24  # Points between a row and a line that continues it.
HEADING_PITCH = 14  # Points between the two lines of a stacked heading.
ALIGNED = 6  # How far cells of one column may be from a shared edge.
HEADING_CELLS = 3  # A line of fewer titles is not taken for a heading.
OLD_DAYS = 3 * 365  # A date this much before the latest one is not a service date.
TITLE_WORDS = 4  # A longer heading is not sent.
TITLE_CHARS = 40


def _names(**headings: str) -> dict[str, str]:
    return {name: kind for kind, names in headings.items() for name in names.split("|")}


# Exact headings settle which of two like columns is meant. No table depends on them.
_HEADINGS = _names(
    date="date|dos|svc date|service date|date of service|date of care|care date|day",
    time="time|at|clock|service time|svc time",
    code="code|cpt|cpt code|hcpcs|cpt/hcpcs|proc code|procedure code|charge code",
    modifiers="mod|mods|modifier",
    units="units|unit|un|qty|quantity|ct|count|volume|how many",
    billed="charge|charges|amount|chg|total charge|total charges|charge amount"
    "|extended amount|billed|charged|amount billed|billed amount|provider billed|provider asked",
    discount="discount|adjustment|adjustments",
    allowed="allowed|allowed amount|plan rate",
    planPaid="plan paid|insurance paid|plan pays|paid by plan|we paid|plan's part",
    owes="you owe|you pay|you may owe|patient owes|patient responsibility|amount you owe|your part",
)
_BILLING_TEXT = re.compile(
    r"\b(?:description|desc|service|procedure|item|charge|care|detail|treatment|received)s?\b",
    re.IGNORECASE,
)
_PERSON = re.compile(
    r"\b(?:patient|member|name|insured|guarantor|provider|physician|doctor|attending|subscriber"
    r"|holder|client|customer|employee|resident|dependent|family|account|surgeon|nurse"
    r"|practitioner|clinician|person|beneficiary|policy|dob|d\.o\.b|born|bd|birth\s?date"
    r"|birthday|birth)(?:'?s)?\b",
    re.IGNORECASE,
)
_NOT_TEXT = re.compile(r"\b(?:date|dos|day|time|number|no|id)\b", re.IGNORECASE)
_TYPES = {"date", "time", "money", "units", "code", "modifier"}
_TOTAL_LABELS = {
    label: kind
    for kind, labels in {
        "charges": "total|charges|total charges|total billed|charges billed|sum of charges"
        "|gross fees|gross charges|all services|cost of care",
        "adjustments": "adj|adjustments|less adjustments|discounts|discount|savings|reductions"
        "|contract reduction|allowance|write-off",
        "insurancePaid": "insurance paid|insurance payments|less insurance|ins pmt|coverage paid"
        "|paid by your plan|your insurer paid|payer payments|plan paid|third-party receipts",
        "patientDue": "amount due|balance|balance due|your balance|current balance"
        "|account balance|amount you owe|you owe|total you owe|total of your part|your share"
        "|you are responsible for|what is left for you|please pay|pay this amount"
        "|patient responsibility|net patient due|patient due",
    }.items()
    for label in labels.split("|")
}
_SUMS_UP = re.compile(r"\b(?:sub-?total|total|balance)\b", re.IGNORECASE)
_SUBTOTAL = re.compile(r"^\W*sub-?total\b", re.IGNORECASE)
_TWO_DIGITS = re.compile(r"\d\d")
_KINDS = {
    "date": "date",
    "time": "time",
    "code": "code",
    "modifiers": "modifier",
    "units": "whole number",
    "amount": "amount",
    "text": "text",
}


@dataclass(frozen=True)
class Column:
    """Cells of one kind in one column, on one line of its rows."""

    at: int
    kind: str  # "date", "time", "code", "modifiers", "units", "amount" or "text".
    title: str  # The masked words over it.
    heading: str | None  # The field its heading names exactly.
    person: bool  # Its heading points to a person or party.
    described: bool  # Text whose heading says it describes charges.
    small: bool  # Whole numbers, all of two digits, which may be modifiers.


@dataclass(frozen=True)
class Row:
    """One printed charge, read from the cells of its own lines."""

    page: int
    box: tuple[float, float, float, float]
    cells: dict[str, str]  # Column key to the text of its cell.
    unread: frozenset[str]  # Fields that may be printed but were not read.


@dataclass(frozen=True)
class Total:
    value: str
    page: int
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class Prepared:
    header: Header
    readable: bool  # False when the charge table could not be recognised.
    charges: tuple[Row, ...]
    columns: dict[str, Column]
    totals: dict[str, Total]  # "charges", "adjustments", "insurancePaid", "patientDue".
    unclear_totals: frozenset[str]  # Totals printed with two different amounts.
    unread: int  # Lines with an amount that belong to no row or total.
    month_first: bool


class TableText:
    """The only text a model may be given. Only `question` can create one."""

    def __init__(self, text: str, _key: object) -> None:
        if _key is not _KEY:
            raise TypeError("TableText comes only from question()")
        self._text = text

    def numbered(self) -> str:
        return self._text

    def __repr__(self) -> str:
        return f"TableText({len(self._text)} characters)"


_KEY = object()


def _sendable(title: str) -> bool:
    """Whether the words over a column may be sent: a short title about no person."""
    return (
        0 < len(title) <= TITLE_CHARS
        and len(title.split()) <= TITLE_WORDS
        and not any(c.isdigit() or c == "[" for c in title)
        and not _PERSON.search(title)
    )


def _facts(prepared: Prepared, key: str, numbers: dict[str, int]) -> list[str]:
    """What code can say about a column without quoting it, from a fixed list."""
    filled = all(key in row.cells for row in prepared.charges)
    facts = ["filled in every row" if filled else "not filled in every row"]
    if prepared.columns[key].kind != "amount":
        return facts
    for other, number in numbers.items():
        if other == key or prepared.columns[other].kind != "amount":
            continue
        pairs = [
            (_size(row.cells[key]), _size(row.cells[other]))
            for row in prepared.charges
            if key in row.cells and other in row.cells
        ]
        if pairs and all(a == b for a, b in pairs):
            facts.append(f"always equal to column {number}")
        elif pairs and all(a <= b for a, b in pairs):
            facts.append(f"never larger than column {number}")
    return facts


def _size(cell: str) -> int:
    found = MONEY.fullmatch(cell)
    return abs(cents_of(found) or 0) if found else 0


def question(prepared: Prepared, asked: list[str]) -> tuple[TableText, dict[int, str]] | None:
    """What a model is asked about the columns `asked`, and its number for each.

    It holds each column's number, kind and heading, and no value from any cell.
    None when no column in question has a heading to go on.
    """
    numbers = {key: number for number, key in enumerate(prepared.columns, start=1)}
    wanted = {numbers[k]: k for k in asked if _sendable(prepared.columns[k].title)}
    if not wanted:
        return None
    lines = []
    for key, number in numbers.items():
        column = prepared.columns[key]
        heading = f'"{column.title}"' if _sendable(column.title) else "unknown heading"
        facts = "".join(f"; {fact}" for fact in _facts(prepared, key, numbers))
        lines.append(f"Column {number}: {_KINDS[column.kind]}; {heading}{facts}")
    lines.append(f"Identify: {', '.join(str(number) for number in wanted)}")
    return TableText("\n".join(lines), _KEY), wanted


@dataclass
class _Column:
    x0: float
    x1: float
    title: str = ""  # The words of the heading over it.
    second: str = ""  # From a second line of headings.

    @property
    def person(self) -> bool:
        return bool(_PERSON.search(f"{self.title} {self.second}"))

    @property
    def described(self) -> bool:
        title = f"{self.title} {self.second}"
        return bool(_BILLING_TEXT.search(title)) and not (self.person or _NOT_TEXT.search(title))


@dataclass
class _Open:
    """A row while its lines are being read."""

    page: int
    cells: dict[tuple[int, int, str], str] = field(default_factory=dict)
    words: list[Word] = field(default_factory=list)
    unread: set[str] = field(default_factory=set)

    def add(self, at: int, depth: int, kind: str, value: str) -> None:
        if self.cells.setdefault((at, depth, kind), value) != value:
            self.unread.add(kind)


def _plain(text: str) -> str:
    return " ".join(text.split()).strip(" .:#*").casefold()


def _codes(text: str, fields: set[str]) -> dict[str, str] | None:
    """A cell of codes and modifiers only."""
    found: dict[str, str] = {}
    modifiers = []
    for word in tokens(text):
        if "code" in fields and CODE.fullmatch(word) and "code" not in found:
            found["code"] = word
        elif {"code", "modifier"} & fields and (
            MODIFIER.fullmatch(word) or _TWO_DIGITS.fullmatch(word)
        ):
            modifiers.append(word)
        else:
            return None
    if modifiers:
        found["modifiers"] = " ".join(modifiers)
    return found or None


def _typed(text: str, fields: set[str] = _TYPES) -> dict[str, str] | None:
    """What a cell holds, if all of it is of a type that cannot carry a name."""
    if "date" in fields and (found := DATE.match(text)):
        rest = text[found.end() :].strip()
        if not rest:
            return {"date": found[0]}
        if "time" in fields and clock(rest):
            return {"date": found[0], "time": rest}
    if "time" in fields and clock(text) and ":" in text:
        return {"time": text}
    if "money" in fields and MONEY.fullmatch(text) and amounts(text):
        return {"money": text}
    if "time" in fields and clock(text):
        return {"time": text}
    if "units" in fields and re.fullmatch(r"\d{1,3}", text):
        return {"units": text}
    return _codes(text, fields)


def _leading_code(text: str) -> str | None:
    code, _, rest = text.partition(" ")
    return code if rest and CODE.fullmatch(code) and not code.isdigit() else None


def _missed(text: str) -> set[str]:
    """The fields that text which is not sent may hold."""
    words = tokens(DATE.sub(" ", text))
    found = set()
    if DATE.search(text):
        found.add("date")
    if any(clock(word) for word in words if ":" in word):
        found.add("time")
    if any(CODE.fullmatch(word) and not word.isdigit() for word in words):
        found.add("code")
    if any(MODIFIER.fullmatch(word) or _TWO_DIGITS.fullmatch(word) for word in words):
        found.add("modifiers")
    if amounts(text):
        found.add("amount")
    return found


def _column_of(left: float, right: float, columns: list[_Column]) -> int | None:
    """The column that shares an edge with a cell, or else overlaps it the most."""
    for at, column in enumerate(columns):
        if abs(left - column.x0) <= ALIGNED or abs(right - column.x1) <= ALIGNED:
            return at
    over = {
        at: min(right, column.x1) - max(left, column.x0)
        for at, column in enumerate(columns)
        if left < column.x1 and right > column.x0
    }
    return max(over, key=over.__getitem__) if over else None


def _columns(rows: list[list[Cell]]) -> list[_Column]:
    """Columns as the cells of the rows make them, the fullest row first."""
    columns: list[_Column] = []
    for cells in sorted(rows, key=len, reverse=True):
        used: set[int] = set()
        for cell in cells:
            at = _column_of(cell.x0, cell.words[-1].x1, columns)
            if at is None or at in used:
                columns.append(_Column(cell.x0, cell.words[-1].x1))
                at = len(columns) - 1
            used.add(at)
    return sorted(columns, key=lambda column: column.x0)


def _totals(cells: list[Cell]) -> list[tuple[str, str, tuple[Word, ...]]]:
    """(kind, amount, words) for each recognised label with an amount on this line."""
    found = []
    for position, cell in enumerate(cells):
        money = [m for m in MONEY.finditer(cell.text) if amounts(m[0])]
        if len(money) != 1 or cell.text[money[0].end() :].strip():
            continue
        label, words = cell.text[: money[0].start()], cell.words
        if not label.strip() and position:
            label, words = cells[position - 1].text, cells[position - 1].words + words
        if kind := _TOTAL_LABELS.get(_plain(label)):
            found.append((kind, money[0][0], words))
    return found


def _lone_date(text: str) -> bool:
    rest = DATE.sub("", text)
    return bool(DATE.search(text)) and not re.sub(r"(?i)date|of|service|\W", "", rest)


@dataclass
class _Line:
    """What one line is, before any table is found."""

    cells: list[Cell]
    page: int
    y: float
    money: list[float]  # The right edge of each amount.
    charge: bool  # Could print a charge.
    keyed: bool  # Has a date or a code of its own.
    total: bool  # A recognised total.
    heading: bool  # Could be a line of column titles.


def _classify(line: Line, cells: list[Cell], dated: bool) -> _Line:
    typed = [_typed(cell.text) or {} for cell in cells]
    money = [c.words[-1].x1 for c, found in zip(cells, typed, strict=True) if "money" in found]
    keyed = any({"date", "code"} & set(found) for found in typed) or any(
        _leading_code(cell.text) for cell in cells
    )
    summing = _plain(cells[0].text) in _TOTAL_LABELS or bool(
        _SUBTOTAL.search(line.text) or (not keyed and _SUMS_UP.search(line.text))
    )
    total = bool(_totals(cells)) and not keyed
    return _Line(
        cells,
        line.page,
        line.words[0].y0,
        money,
        bool(money) and (keyed or dated) and not summing and not total,
        keyed,
        total,
        len(cells) >= HEADING_CELLS
        and ":" not in line.text
        and not any(c.isdigit() for c in line.text),
    )


def _within_rows(found: list[_Line]) -> None:
    """A line right under a charge, at the pitch of a row, is part of it and not a heading.

    Unless two of its cells are column titles this module knows.
    """
    last: _Line | None = None
    for line in found:
        if line.charge:
            last = line
        elif (
            last
            and line.page == last.page
            and not line.total
            and line.y - last.y <= LINE_PITCH
            and sum(_plain(cell.text) in _HEADINGS for cell in line.cells) < 2
        ):
            line.heading, last = False, line
        else:
            last = None


def _runs(found: list[_Line]) -> list[tuple[list[int], bool]]:
    """Charge lines that sit together, and whether a total precedes them on the page."""
    runs: list[tuple[list[int], bool]] = []
    open_run: list[int] | None = None
    last_y, page, closed = 0.0, 0, False
    for index, line in enumerate(found):
        if line.page != page:
            page, open_run, closed = line.page, None, False
        if open_run and (line.y - last_y > ROW_GAP or line.heading):
            open_run = None
        if line.charge:
            aligned = open_run and any(
                abs(a - b) <= ALIGNED for i in open_run for a in found[i].money for b in line.money
            )
            if not aligned:
                open_run = []
                runs.append((open_run, closed))
            open_run.append(index)  # type: ignore[union-attr]
        elif line.total:
            open_run, closed = None, closed or bool(runs)
        last_y = line.y if open_run else last_y
    return runs


class _Reading:
    """Takes the rows, their columns and the unread lines from each run."""

    def __init__(self, lines: list[Line], found: list[_Line], known: Identity) -> None:
        self.lines, self.found, self.known = lines, found, known
        self.opened: list[
            tuple[
                dict[tuple[int, int, str], str],
                int,
                tuple[float, float, float, float],
                frozenset[str],
            ]
        ] = []
        self.all: list[_Column] = []  # The columns of the document.
        self.done: set[int] = set()  # Lines that are accounted for.
        self.spans: list[tuple[int, int]] = []  # First and last line of each table.
        self.starts: set[float] = set()  # Where the text of rows begins.
        self.recent = date.min
        self.unread_lines = 0

    def masked(self, page: int, words: tuple[Word, ...]) -> str:
        return " ".join(word.text for word in redact(Line(page, words), self.known).words)

    def old(self, value: str) -> bool:
        day = next(dates(value), None)
        return day is not None and (self.recent - day).days > OLD_DAYS

    def heading_of(self, first: int) -> list[int]:
        """The lines that may head a table, the upper one first.

        Where two such lines are stacked, the lower one may as well be data.
        """
        for index in range(first - 1, max(first - 6, -1), -1):
            line = self.found[index]
            if line.page != self.found[first].page or self.found[first].y - line.y > ROW_GAP:
                break
            if line.charge:
                break
            if line.heading:
                block = [index]
                while (
                    index
                    and self.found[index - 1].heading
                    and self.found[index - 1].page == line.page
                    and self.found[index].y - self.found[index - 1].y <= LINE_PITCH
                ):
                    index -= 1
                    block.insert(0, index)
                return block
        return []

    def aligned(self, rows: list[int]) -> list[int]:
        """A line with neither a date nor a code must line its text up with another row."""
        starts = {i: {c.x0 for c in self.found[i].cells if _typed(c.text) is None} for i in rows}
        return [
            i
            for i in rows
            if self.found[i].keyed
            or any(
                abs(a - b) <= ALIGNED
                for other in rows
                if other != i
                for a in starts[i]
                for b in starts[other]
            )
        ]

    def run(self, rows: list[int], after_total: bool) -> None:
        block = self.heading_of(rows[0])
        heading = block[0] if block else None
        if heading:
            above = self.lines[heading - 1].text
            if "payment" in above.casefold() and not amounts(above):
                return  # A list of payments can be headed like charges.
        rows = self.aligned(rows)
        if not rows:
            return
        columns = _columns([self.found[i].cells for i in rows])
        heading = next((i for i in block if self.titles(i, columns)), None)
        second = None
        if heading is not None:
            self.entitle(columns, heading)
            under = heading + 1
            if (
                under not in rows
                and self.found[under].y - self.found[heading].y <= HEADING_PITCH
                and not any(c.isdigit() for c in self.lines[under].text)
            ):
                second = under
                self.entitle(columns, under, second=True)
        cells = [c for i in rows for c in self.found[i].cells]
        coded = any("code" in (_typed(c.text) or {}) for c in cells)
        named = any(c.described or _HEADINGS.get(_plain(c.title)) == "code" for c in columns)
        if (len(rows) < 2 and not named) or (after_total and not coded):
            return
        start = rows[0] if heading is None else heading + 1
        while heading is None and start and _lone_date(self.lines[start - 1].text):
            start -= 1
        opened = self.read(start, rows, columns, second)
        self.close(opened, columns, second is not None)
        self.done.update(i for i in (heading, second) if i is not None)
        self.spans.append((start if heading is None else heading, max(self.done)))

    def titles(self, index: int, columns: list[_Column]) -> bool:
        """Whether a line's cells sit over enough of the columns to be their headings."""
        over = {_column_of(cell.x0, cell.words[-1].x1, columns) for cell in self.found[index].cells}
        return len(over - {None}) >= min(HEADING_CELLS, len(columns))

    def entitle(self, columns: list[_Column], index: int, second: bool = False) -> None:
        for cell in self.found[index].cells:
            at = _column_of(cell.x0, cell.words[-1].x1, columns)
            if at is None:
                continue
            title = self.masked(self.found[index].page, cell.words)
            if second:
                columns[at].second = title
            else:
                columns[at].title = f"{columns[at].title} {title}".strip()

    def read(
        self, start: int, rows: list[int], columns: list[_Column], second: int | None
    ) -> list[_Open]:
        """Walk the table and give each line of it to its row."""
        opened: list[_Open] = []
        day: str | None = None
        row: _Open | None = None
        headed = False  # The row's date is from a heading above it.
        last_y, depth = 0.0, 0
        for index in range(start, len(self.lines)):
            line, text = self.found[index], self.lines[index].text
            if line.page != self.found[rows[0]].page:
                break
            if index in rows:
                row, depth, last_y = _Open(line.page), 0, line.y
                opened.append(row)
                self.read_line(index, row, columns, 0)
                headed = bool(day) and not any(kind == "date" for _, _, kind in row.cells)
                if headed:
                    row.cells[-1, 0, "date"] = str(day)
                continue
            if index > rows[-1] and (not row or line.y - last_y > LINE_PITCH):
                break
            if index == second:
                continue
            if _SUBTOTAL.search(text) or line.total or line.heading:
                row, last_y = None, line.y
                if index > rows[-1]:
                    break
                continue
            if _lone_date(text) and not self.second_date(index, row, columns, last_y):
                day, row, last_y = self.date_heading(index), None, line.y
                continue
            if not row or line.y - last_y > LINE_PITCH or self.charges_again(line, columns):
                row = None  # Not part of the row above; perhaps a charge that was not read.
                if DATE.search(text):
                    day = None  # A date that is not understood ends the one above.
                continue
            depth, last_y = depth + 1, line.y
            before = set(row.unread)
            self.read_line(index, row, columns, depth)
            if "date" in row.unread - before:
                day = None  # It may be the heading of the rows that follow.
                if headed:
                    row.unread.discard("date")
        return opened

    def charges_again(self, line: _Line, columns: list[_Column]) -> bool:
        billed = [c.x1 for c in columns if _HEADINGS.get(_plain(c.title)) == "billed"]
        return any(abs(x - edge) <= ALIGNED for x in line.money for edge in billed)

    def read_line(self, index: int, row: _Open, columns: list[_Column], depth: int) -> None:
        """Add the values of one line to its row."""
        found_any = False
        for cell in self.found[index].cells:
            at = _column_of(cell.x0, cell.words[-1].x1, columns)
            column = columns[at] if at is not None else _Column(cell.x0, cell.words[-1].x1)
            if at is None and depth:
                columns.append(column)  # Only continuing lines hold something here.
                at = len(columns) - 1
            text = self.masked(row.page, cell.words)
            typed = _typed(text) or {}
            if "money" in typed:
                found = {"amount": text} if at is not None else {}
            elif column.person:
                continue  # Nothing about a person is read, whatever it looks like.
            elif typed:
                found = {} if "date" in typed and self.old(typed["date"]) else typed
                title = _HEADINGS.get(_plain(column.title))
                if title == "modifiers" and _TWO_DIGITS.fullmatch(text):
                    found = {"modifiers": text}
            else:
                code = _leading_code(text)
                found = {"code": code} if code else {}
                if depth == 0 and UNREADABLE not in text:
                    found["text"] = text.partition(" ")[2] if code else text
                else:
                    row.unread |= _missed(cell.text) - {"amount", "code" if code else ""}
                    if re.search(r"[^\W\d_]{2}", DATE.sub("", cell.text)):
                        row.unread.add("description")
            if found and at is not None:
                found_any = True
                row.words += cell.words
                for kind, value in found.items():
                    row.add(at, depth, kind, value)
            elif typed or at is None:
                row.unread |= _missed(cell.text) - {"amount"}
        if found_any:
            self.done.add(index)

    def close(self, opened: list[_Open], columns: list[_Column], titled: bool) -> None:
        """Keep the rows, numbering their columns as those of earlier tables."""
        seen = Counter(key for row in opened for key in row.cells if key[1] and key[2] == "amount")
        for key, count in seen.items():
            # An amount on a continuing line counts only where rows are printed that way.
            if not titled and count < max(2, len(opened) / 2):
                for row in opened:
                    if row.cells.pop(key, None):
                        self.unread_lines += 1
        same: dict[int, int] = {-1: -1}  # A column of this table to one of the document.
        for at, column in enumerate(columns):
            known = _column_of(column.x0, column.x1, self.all)
            if known is None or known in same.values():
                self.all.append(column)
                known = len(self.all) - 1
            elif not self.all[known].title:
                self.all[known].title, self.all[known].second = column.title, column.second
            same[at] = known
        for row in opened:
            x0, y0 = min(w.x0 for w in row.words), min(w.y0 for w in row.words)
            x1, y1 = max(w.x1 for w in row.words), max(w.y1 for w in row.words)
            cells = {(same[at], depth, kind): v for (at, depth, kind), v in row.cells.items()}
            self.opened.append((cells, row.page, (x0, y0, x1, y1), frozenset(row.unread)))

    def collect(self) -> tuple[tuple[Row, ...], dict[str, Column]]:
        """The rows of every table, and what each of their columns is."""
        columns = {}
        for at, depth, kind in sorted({key for cells, *_ in self.opened for key in cells}):
            column = self.all[at] if at >= 0 else _Column(0, 0)
            title = column.second if depth and column.second else column.title
            numbers = [c[at, depth, kind] for c, *_ in self.opened if (at, depth, kind) in c]
            columns[f"{at}.{depth}.{kind}"] = Column(
                at,
                kind,
                title,
                _HEADINGS.get(_plain(title)),
                column.person,
                kind == "text" and column.described,
                kind == "units" and all(_TWO_DIGITS.fullmatch(n) for n in numbers),
            )
        rows = tuple(
            Row(page, box, {f"{a}.{d}.{k}": v for (a, d, k), v in cells.items()}, unread)
            for cells, page, box, unread in self.opened
        )
        return rows, columns

    def second_date(
        self, index: int, row: _Open | None, columns: list[_Column], last_y: float
    ) -> bool:
        """Whether a date alone on a line is the second line of the row above."""
        words = self.lines[index].words
        return bool(
            row
            and not any(kind == "date" for _, _, kind in row.cells)
            and words[0].y0 - last_y < HEADING_PITCH
            and any(
                _HEADINGS.get(_plain(c.title)) == "date"
                and words[0].x0 < c.x1
                and words[-1].x1 > c.x0
                for c in columns
            )
        )

    def date_heading(self, index: int) -> str | None:
        found = DATE.search(self.lines[index].text)
        if not found or self.old(found[0]):
            return None
        self.done.add(index)
        return " ".join(found[0].split())

    def total_like(self, index: int) -> bool:
        """A label and amount that stand apart from where the text of rows begins."""
        line = self.found[index]
        return not line.keyed and not any(
            abs(c.x0 - x) <= ALIGNED for c in line.cells for x in self.starts
        )

    def unread(self, rows: set[int]) -> int:
        if not self.spans:
            return 0
        self.starts = {c.x0 for i in rows for c in self.found[i].cells if _typed(c.text) is None}
        count = self.unread_lines
        for index, line in enumerate(self.lines):
            found = self.found[index]
            if index in rows | self.done or found.total or not amounts(line.text):
                continue
            if _SUBTOTAL.search(line.text) or index < self.spans[0][0] or self.total_like(index):
                continue
            inside = any(
                a <= index
                and (
                    index <= b
                    or (found.page == self.found[b].page and found.y - self.found[b].y <= ROW_GAP)
                )
                for a, b in self.spans
            )
            count += bool(inside or {"code", "date"} & _missed(line.text))
        return count


def _impersonal(value: str | None, known: Identity) -> str | None:
    """A name to store, unless it holds anything that identifies the person."""
    if value is None:
        return None
    words = tuple(Word(word, 0, 0, 0, 0) for word in value.split())
    # A town or street word alone is in many organisations' names, so it does not count.
    names = {word: kind for word, kind in known.words.items() if kind != "ADDRESS"}
    masked = redact(Line(1, words), replace(known, words=names)).text
    return value if masked == " ".join(value.split()) else None


def prepare(lines: list[Line]) -> Prepared:
    cells = split(lines)
    month_first = not is_day_first(" ".join(line.text for line in lines))
    header, numbers = read_header(cells, month_first=month_first)
    known = identity(cells, numbers)
    header = replace(
        header, provider=_impersonal(header.provider, known), plan=_impersonal(header.plan, known)
    )

    found: list[_Line] = []
    totals: dict[str, set[str]] = {}
    total_at: dict[str, Total] = {}
    dated_page = 0  # A page with a date printed on its own, above its rows.
    for line, row in zip(lines, cells, strict=True):
        dated_page = line.page if _lone_date(line.text) else dated_page
        found.append(_classify(line, row, dated_page == line.page))
        if found[-1].charge:
            continue
        for kind, amount, words in _totals(row):
            totals.setdefault(kind, set()).add(amount)
            total_at[kind] = Total(
                amount,
                line.page,
                min(w.x0 for w in words),
                min(w.y0 for w in words),
                max(w.x1 for w in words),
                max(w.y1 for w in words),
            )

    reading = _Reading(lines, found, known)
    soon = date.today() + timedelta(days=365)  # A birth year can read as a future one.
    every = [d for line in lines for d in dates(line.text, month_first=month_first) if d <= soon]
    reading.recent = max(every, default=date.min)
    taken: set[int] = set()
    _within_rows(found)
    for rows, after_total in _runs(found):
        before = len(reading.opened)
        reading.run(rows, after_total)
        if len(reading.opened) > before:
            taken.update(reading.aligned(rows))

    one = {k: total_at[k] for k, seen in totals.items() if len(seen) == 1}
    unclear = frozenset(k for k, seen in totals.items() if len(seen) > 1)
    charges, columns = reading.collect()
    if not charges:
        # A bill without a charge table has totals and no other amounts.
        other = any(amounts(x.text) and not _totals(c) for x, c in zip(lines, cells, strict=True))
        if other or not one:
            return Prepared(header, False, (), {}, {}, unclear, 0, month_first)
    return Prepared(
        header,
        True,
        charges,
        columns,
        one,
        unclear,
        reading.unread(taken),
        month_first,
    )


def prepare_pdf(data: bytes, *, timeout: float = TIMEOUT_SECONDS) -> Prepared:
    """`prepare` for the bytes of a PDF, inside the limits."""
    result = run_limited("medbill_ai.table", data, timeout)
    header = result["header"]
    if header["statement_date"]:
        header["statement_date"] = date.fromisoformat(header["statement_date"])
    return Prepared(
        Header(**header),
        result["readable"],
        tuple(
            Row(r["page"], tuple(r["box"]), r["cells"], frozenset(r["unread"]))
            for r in result["charges"]
        ),
        {key: Column(**column) for key, column in result["columns"].items()},
        {kind: Total(**total) for kind, total in result["totals"].items()},
        frozenset(result["unclear_totals"]),
        result["unread"],
        result["month_first"],
    )


def _to_json(prepared: Prepared) -> dict[str, object]:
    result = asdict(prepared)
    header = result["header"]
    if header["statement_date"]:
        header["statement_date"] = header["statement_date"].isoformat()
    for row in result["charges"]:
        row["unread"] = sorted(row["unread"])
    result["unclear_totals"] = sorted(prepared.unclear_totals)
    return result


if __name__ == "__main__":
    child_main(lambda lines: _to_json(prepare(lines)))
