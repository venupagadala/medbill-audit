"""Find the charge table of a document and read its cells. No cell ever leaves here.

A table is found by the shape of its rows: lines with an amount and a date or a
code, one under the other with their right edges aligned. One row alone counts
only under a heading that names what was charged for. Cells are then known by
what they hold: a date, a time, a code, a modifier, a small whole number, an
amount or text. Which field a column is, `columns` and `extract` decide. Totals
are read by their labels.

Known limits, acceptable only while the documents are fictional:

- Amounts aligned on their left edge are not read; their lines are reported.
- Under a heading that names charges, text from a payments list headed the same
  way, before any total and without "payment" in its title, is read as charges.
- A two-letter modifier or a code of digits written inside a description is not
  noticed.
- Only English total labels and headings are recognised.
- Text under a shape or picture, clipped text and text close to the colour of a
  dark or coloured background are read like any other (see `pdf`).

Reading runs in a child process, within a time and a memory limit: this module run
as a script takes PDF bytes on standard input and writes JSON.
"""

import re
from dataclasses import asdict, dataclass, field, replace
from datetime import date

from medbill_ai.columns import _HEADINGS, MAX_COLUMNS, Column, about_a_person, names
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
    clock,
    is_day_first,
    tokens,
)

ROW_GAP = 72  # A table has ended when nothing of it follows within this many points.
LINE_PITCH = 24  # Points between a row and a line that continues it.
HEADING_PITCH = 14  # Points between the two lines of a stacked heading.
ALIGNED = 6  # How far cells of one column may be from a shared edge.
HEADING_CELLS = 3  # A line of fewer titles is not taken for a heading.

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
# A dated line made of these words alone carries a sum forward and is no charge.
_CARRIED = frozenset(
    "amount balance brought carried charges daily date day due for forward of previous prior "
    "sub subtotal to total usd".split()
)
_TWO_DIGITS = re.compile(r"\d\d")
_SSN = re.compile(r"\d{3}-?\d{2}-?\d{4}")
_SIGN = re.compile(r"(?i)[\s()$*]*(?:-|cr|credit|\(|\))[\s()$*]*")  # A sign on its own.
_DIGIT_MODIFIER = re.compile(r"[A-Z]\d|\d[A-Z]")  # Two letters are often a word.


@dataclass(frozen=True)
class Row:
    """One printed charge, read from the cells of its own lines."""

    table: int
    page: int
    box: tuple[float, float, float, float]
    cells: dict[str, str]  # Column key to the text of its cell. The key starts with the table.
    day: str | None  # From a line above the rows that holds only a date.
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


@dataclass
class _Column:
    x0: float
    x1: float
    title: str = ""  # The words of the heading over it.
    second: str = ""  # From a second line of headings, for lines that continue a row.

    @property
    def headed(self) -> bool:
        return bool(self.title or self.second)


@dataclass
class _Open:
    """A row while its lines are being read."""

    page: int
    day: str | None = None
    cells: dict[tuple[int, int, str], str] = field(default_factory=dict)
    words: list[Word] = field(default_factory=list)
    unread: set[str] = field(default_factory=set)

    def add(self, at: int, depth: int, kind: str, value: str) -> None:
        if self.cells.setdefault((at, depth, kind), value) != value:
            self.unread.add("amount" if kind == "amount" else kind)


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


def _inside(text: str) -> set[str]:
    """The fields that a description may also hold, which its text does not give."""
    words = tokens(DATE.sub(" ", text))
    found = set()
    if DATE.search(text):
        found.add("date")
    if any(clock(word) for word in words if ":" in word):
        found.add("time")
    if any(CODE.fullmatch(word) and not word.isdigit() for word in words):
        found.add("code")
    if any(_DIGIT_MODIFIER.fullmatch(word) for word in words):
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
    said = {word.casefold() for word in re.findall(r"[A-Za-z]+", DATE.sub(" ", line.text))}
    summing = _plain(cells[0].text) in _TOTAL_LABELS or bool(
        _SUBTOTAL.search(line.text)
        or (_SUMS_UP.search(line.text) and (not keyed or said <= _CARRIED))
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
    page, closed = 0, False
    for index, line in enumerate(found):
        if line.page != page:
            page, open_run, closed = line.page, None, False
        if line.heading:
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
    return runs


class _Reading:
    """Takes the rows, their columns and the unread lines from each run."""

    def __init__(self, lines: list[Line], found: list[_Line], known: Identity) -> None:
        self.lines, self.found, self.known = lines, found, known
        self.tables: list[list[_Column]] = []
        # Table, cells, page, box, date from above, unread.
        self.opened: list[
            tuple[
                int,
                dict[tuple[int, int, str], str],
                int,
                tuple[float, float, float, float],
                str | None,
                frozenset[str],
            ]
        ] = []
        self.done: set[int] = set()  # Lines that are accounted for.
        self.spans: list[tuple[int, int]] = []  # First and last line of each table.
        self.too_wide = False

    def masked(self, page: int, words: tuple[Word, ...]) -> str:
        return " ".join(word.text for word in redact(Line(page, words), self.known).words)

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
        if block and block[0]:
            above = self.lines[block[0] - 1].text
            if "payment" in above.casefold() and not amounts(above):
                return  # A list of payments can be headed like charges.
        rows = self.aligned(rows)
        if not rows:
            return
        columns = _columns([self.found[i].cells for i in rows])
        if len(columns) > MAX_COLUMNS:
            self.too_wide = True
            return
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
            columns.sort(key=lambda column: column.x0)
        cells = [c for i in rows for c in self.found[i].cells]
        coded = any("code" in (_typed(c.text) or {}) for c in cells)
        named = any({"code", "description"} & names(c.title) for c in columns)
        if (len(rows) < 2 and not named) or (after_total and not coded):
            return
        start = rows[0] if heading is None else heading + 1
        self.close(self.read(start, rows, columns, second), columns)
        self.done.update(i for i in (heading, second) if i is not None)
        self.spans.append((start if heading is None else heading, max(self.done)))

    def titles(self, index: int, columns: list[_Column]) -> bool:
        """Whether a line's cells sit over enough of the columns to be their headings."""
        over = {_column_of(cell.x0, cell.words[-1].x1, columns) for cell in self.found[index].cells}
        return len(over - {None}) >= min(HEADING_CELLS, len(columns))

    def entitle(self, columns: list[_Column], index: int, second: bool = False) -> None:
        for cell in self.found[index].cells:
            at = _column_of(cell.x0, cell.words[-1].x1, columns)
            if at is None:  # A column the rows of this run leave empty.
                columns.append(_Column(cell.x0, cell.words[-1].x1))
                at = len(columns) - 1
            column = columns[at]
            if second:
                column.second = f"{column.second} {cell.text}".strip()
            else:
                column.title = f"{column.title} {cell.text}".strip()

    def read(
        self, start: int, rows: list[int], columns: list[_Column], second: int | None
    ) -> list[_Open]:
        """Walk the table and give each line of it to its row."""
        opened: list[_Open] = []
        day: str | None = None
        row: _Open | None = None
        last_y, depth = 0.0, 0
        for index in range(start, len(self.lines)):
            line, text = self.found[index], self.lines[index].text
            if line.page != self.found[rows[0]].page:
                break
            if index in rows:
                row, depth, last_y = _Open(line.page, day), 0, line.y
                opened.append(row)
                self.read_line(index, row, columns, 0)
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
            if _lone_date(text):
                dated = row and (row.day or any(kind == "date" for *_, kind in row.cells))
                if row and not dated and line.y - last_y < HEADING_PITCH:
                    row.unread.add("date")  # The row's own date, or the next rows'.
                    day = None
                else:
                    day, row = self.date_heading(index), None
                last_y = line.y
                continue
            # An amount under a row, where rows are one line each, is another charge.
            if not row or line.y - last_y > LINE_PITCH or (line.money and second is None):
                row = None
                if DATE.search(text):
                    day = None  # A date that is not understood ends the one above.
                continue
            depth, last_y = depth + 1, line.y
            before = set(row.unread)
            self.read_line(index, row, columns, depth)
            if "date" in row.unread - before:
                day = None  # It may be the heading of the rows that follow.
                if row.day:
                    row.unread.discard("date")
        return opened

    def read_line(self, index: int, row: _Open, columns: list[_Column], depth: int) -> None:
        """Add the values of one line to its row. Whatever is not added is marked unread."""
        found_any = False
        for cell in self.found[index].cells:
            at = _column_of(cell.x0, cell.words[-1].x1, columns)
            if at is None:  # Only continuing lines hold something here.
                columns.append(_Column(cell.x0, cell.words[-1].x1))
                at = len(columns) - 1
            column = columns[at]
            text = self.masked(row.page, cell.words)
            if _SIGN.fullmatch(text):
                row.unread.add("amount")  # It may turn an amount into a credit.
                continue
            typed = _typed(text) or {}
            if "money" in typed:
                found = {"amount": text}
            elif about_a_person(f"{column.title} {column.second}"):
                continue  # Nothing about a person is read, whatever it looks like.
            elif typed and not (
                depth == 0
                and typed.keys() == {"modifiers"}
                and "description" in names(column.title)
            ):
                found = typed
                if "units" in typed and "modifiers" in names(column.title):
                    found = {"modifiers": text} if _TWO_DIGITS.fullmatch(text) else typed
                if depth and not column.second and "time" in found and ":" not in found["time"]:
                    row.unread.add("time")
                    continue
            else:
                code = _leading_code(text)
                found = {"code": code} if code else {}
                rest = text.partition(" ")[2] if code else text
                if depth == 0 and UNREADABLE not in text:
                    found["text"] = rest
                    row.unread |= _inside(rest)
                else:
                    row.unread |= _inside(rest) | {"description"}
            if found:
                found_any = True
                row.words += cell.words
                for kind, value in found.items():
                    row.add(at, depth, kind, value)
        if found_any:
            self.done.add(index)

    def place(self, columns: list[_Column]) -> tuple[int, list[int]]:
        """The table these columns belong to, and where each of them is in it.

        An earlier table is continued only under the same headings, or with none
        of its own and every column where one of that table is.
        """
        titles = [(c.title, c.second) for c in columns if c.headed]
        for number, have in enumerate(self.tables):
            headed = [i for i, c in enumerate(have) if c.headed]
            if titles and titles != [(have[i].title, have[i].second) for i in headed]:
                continue
            in_turn = iter(headed)
            places = [next(in_turn) if c.headed else _column_of(c.x0, c.x1, have) for c in columns]
            known = [at for at in places if at is not None]
            if len(set(known)) != len(known) or (not titles and len(known) != len(places)):
                continue
            for index, at in enumerate(places):
                if at is None:
                    places[index] = len(have)
                    have.append(columns[index])
            return number, [at for at in places if at is not None]
        self.tables.append(list(columns))
        return len(self.tables) - 1, list(range(len(columns)))

    def close(self, opened: list[_Open], columns: list[_Column]) -> None:
        table, places = self.place(columns)
        for row in opened:
            x0, y0 = min(w.x0 for w in row.words), min(w.y0 for w in row.words)
            x1, y1 = max(w.x1 for w in row.words), max(w.y1 for w in row.words)
            cells = {(places[at], depth, kind): v for (at, depth, kind), v in row.cells.items()}
            box = (x0, y0, x1, y1)
            self.opened.append((table, cells, row.page, box, row.day, frozenset(row.unread)))

    def collect(self) -> tuple[tuple[Row, ...], dict[str, Column]]:
        """The rows of every table, and what each of their columns is."""
        columns = {}
        for table, at, depth, kind in sorted(
            {(table, *key) for table, cells, *_ in self.opened for key in cells}
        ):
            column = self.tables[table][at]
            title = column.second if depth else column.title
            columns[f"{table}.{at}.{depth}.{kind}"] = Column(kind, title, depth > 0)
        rows = tuple(
            Row(
                table,
                page,
                box,
                {f"{table}.{a}.{d}.{k}": v for (a, d, k), v in cells.items()},
                day,
                unread,
            )
            for table, cells, page, box, day, unread in self.opened
        )
        return rows, columns

    def date_heading(self, index: int) -> str | None:
        found = DATE.search(self.lines[index].text)
        if not found:
            return None
        self.done.add(index)
        return " ".join(found[0].split())

    def unread(self, rows: set[int]) -> int:
        """Lines with an amount, in or near a table, that belong to no row or total."""
        if not self.spans:
            return 0
        count = 0
        for index, line in enumerate(self.lines):
            found = self.found[index]
            if index in rows | self.done or found.total or not amounts(line.text):
                continue
            if _SUBTOTAL.search(line.text) or index < self.spans[0][0]:
                continue
            inside = any(
                a <= index
                and (
                    index <= b
                    or (found.page == self.found[b].page and found.y - self.found[b].y <= ROW_GAP)
                )
                for a, b in self.spans
            )
            count += bool(inside or {"code", "date"} & _inside(line.text))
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


def _own(number: str | None, identifiers: set[str]) -> str | None:
    if number is None or _SSN.fullmatch(number):
        return None
    bare = "".join(c for c in number.casefold() if c.isalnum())
    return None if bare in identifiers else number


def prepare(lines: list[Line]) -> Prepared:
    cells = split(lines)
    month_first = not is_day_first(" ".join(line.text for line in lines))
    first = next(
        (i for i, row in enumerate(cells) if _classify(lines[i], row, False).charge), len(lines)
    )
    above = [row for row in cells[:first] if len(row) < HEADING_CELLS]
    header, numbers = read_header(cells, above, month_first=month_first)
    # A member or social security number is no account or claim number.
    mine = identity(cells, []).numbers
    header = replace(header, account=_own(header.account, mine), claim=_own(header.claim, mine))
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
    if reading.too_wide:
        return Prepared(header, False, (), {}, {}, unclear, 0, month_first)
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
            Row(
                r["table"],
                r["page"],
                tuple(r["box"]),
                r["cells"],
                r["day"],
                frozenset(r["unread"]),
            )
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
