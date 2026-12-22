"""Decide what may be sent to a model: the cells of a charge table, and nothing else.

A table begins at a line of recognised billing headings. Each cell below it belongs
to one column or to none. A cell is sent only when its column is recognised and its
text is what that column holds: a date, a code, an amount and so on. A description
must also start where its column starts. A date printed above several rows is sent
as that date alone. Totals are read here and never sent. Every other line is sent
empty, so that line numbers stay the same, and what may matter in it is recorded.
When no table can be told apart, nothing is sent.

Known limits, acceptable only while the documents are fictional:

- Whatever is printed in a description cell of a charge row is sent, apart from the
  identity values that `mask` finds. So a name typed there is sent, and so is a name
  in a payments list or summary box that is headed like a charge table and comes
  before any total.
- Only English headings and total labels are recognised. A table without a repeated
  heading on a later page is not read, and is reported.
- Text under a shape or picture, clipped text and text close to the colour of a
  dark or coloured background are read like any other (see `pdf`).

Reading and choosing run in a child process, within a time and a memory limit:
this module run as a script takes PDF bytes on standard input and writes JSON.
"""

import re
from dataclasses import asdict, dataclass, field
from datetime import date

from medbill_ai.header import Header, read_header
from medbill_ai.layout import Cell, split
from medbill_ai.mask import Identity, identity, redact
from medbill_ai.pdf import TIMEOUT_SECONDS, UNREADABLE, Line, Word, child_main, run_limited
from medbill_ai.values import CODE, DATE, MODIFIER, MONEY, amounts, clock, is_day_first, tokens

POINTS_PER_CHARACTER = 4.5
ROW_GAP = 72  # A table has ended when nothing of it follows within this many points.
LINE_PITCH = 24  # Points between a row and a line that continues it.
HEADING_PITCH = 14  # Points between the two lines of a stacked heading.
ALIGNED = 6  # How far a description may start from where its column starts.
OVERLAP = 4


def _names(**headings: str) -> dict[str, tuple[str, ...]]:
    return {name: (kind,) for kind, names in headings.items() for name in names.split("|")}


_HEADINGS = _names(
    date="date|dos|svc date|service date|date of service|date of care|care date|posted for|day",
    time="time|at|clock|service time|svc time",
    code="code|cpt|cpt code|hcpcs|cpt/hcpcs|proc|proc code|procedure code|charge code"
    "|service code|billing code|internal code|ref|hcode|cpx",
    modifier="mod|mods|modifier|md|flag",
    description="description|description of service|description of services|service description"
    "|charge description|detail|details|item|service|services|service provided|services provided"
    "|what you received|care provided|care|procedure",
    units="units|unit|un|qty|quantity|ct|count|volume|how many|times",
    billed="charge|charges|amount|chg|amt|fee|price|cost|total|total charge|total charges"
    "|charge amount|extended amount|billed|charged|amount billed|billed amount|provider billed"
    "|provider asked",
    discount="discount|adjustment|adjustments|savings|reduction",
    allowed="allowed|allowed amount|plan rate|approved",
    planPaid="plan paid|we paid|insurance paid|plan pays|paid by plan|plan's part",
    owes="you owe|you pay|your part|your share|you may owe|patient owes|patient responsibility"
    "|amount you owe",
) | {"service / code": ("description", "code"), "when": ("date", "time")}
_MONEY_FIELDS = ("billed", "discount", "allowed", "planPaid", "owes")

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


@dataclass(frozen=True)
class Row:
    """One printed charge, read from the cells of its own lines."""

    number: int  # The line its charge is on, from 1.
    lines: tuple[int, ...]  # The number of every line it sits on.
    values: dict[str, str]  # Field to the text of its cell, as sent.
    unread: frozenset[str]  # Fields that are printed but could not be told or were not sent.


@dataclass(frozen=True)
class Total:
    value: str
    page: int
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class _Column:
    x0: float
    x1: float
    fields: tuple[str, ...]  # On the line of the charge.
    below: tuple[str, ...] = ()  # On the lines that continue it.


@dataclass
class _Open:
    """A row while its lines are being read."""

    number: int
    lines: list[int]
    values: dict[str, str] = field(default_factory=dict)
    unread: set[str] = field(default_factory=set)
    headed: bool = False  # Its date is from a heading above, not from its own lines.

    def add(self, name: str, value: str) -> None:
        if name in self.unread or self.values.setdefault(name, value) != value:
            self.values.pop(name, None)
            self.unread.add(name)

    def close(self) -> Row:
        values = {k: v for k, v in self.values.items() if k not in self.unread}
        return Row(self.number, tuple(self.lines), values, frozenset(self.unread))


def _plain(text: str) -> str:
    return " ".join(text.split()).strip(" .:#*").casefold()


def _heading(cells: list[Cell]) -> list[_Column] | None:
    """The columns of a charge table, if this line is its heading.

    A charge table names an amount, what was charged for (a description or a code)
    and at least one more thing about a charge. A summary box or coupon does not.
    """
    columns = [
        _Column(cell.x0, cell.words[-1].x1, _HEADINGS.get(_plain(cell.text), ())) for cell in cells
    ]
    fields = [name for column in columns for name in column.fields]
    if (
        sum(bool(column.fields) for column in columns) >= 3
        and "billed" in fields
        and ("description" in fields or "code" in fields)
        and {"date", "time", "code", "units"} & set(fields)
    ):
        return columns
    return None


def _stacked(columns: list[_Column], cells: list[Cell]) -> bool:
    """Whether this is a second line of headings; if so, it is added to the columns."""
    pairs = []
    for cell in cells:
        fields = _HEADINGS.get(_plain(cell.text))
        over = [c for c in columns if cell.x0 < c.x1 and cell.words[-1].x1 > c.x0]
        if not fields or len(over) != 1:
            return False
        pairs.append((over[0], fields))
    for column, fields in pairs:
        column.below += fields
    return bool(pairs)


def _column_of(cell: Cell, columns: list[_Column]) -> _Column | None:
    text = {"description", "code"}
    for column in columns:
        if text & set(column.fields) and abs(cell.x0 - column.x0) <= ALIGNED:
            return column
    left, right = cell.x0, cell.words[-1].x1
    over = [c for c in columns if left < c.x1 + OVERLAP and right > c.x0 - OVERLAP]
    if over:
        return max(over, key=lambda c: min(right, c.x1) - max(left, c.x0))
    before = [c for c in columns if c.x0 <= left]
    return before[-1] if before else None


def _codes(text: str, fields: set[str]) -> dict[str, str] | None:
    """A cell of codes and modifiers only, as a column of that kind holds them."""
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


def _typed(text: str, fields: set[str]) -> dict[str, str] | None:
    """What a cell holds, if all of it is something its column can hold."""
    if "date" in fields and (found := DATE.match(text)):
        rest = text[found.end() :].strip()
        if not rest:
            return {"date": found[0]}
        if "time" in fields and clock(rest):
            return {"date": found[0], "time": rest}
    if "time" in fields and clock(text):
        return {"time": text}
    money = next((name for name in _MONEY_FIELDS if name in fields), None)
    if money and MONEY.fullmatch(text) and amounts(text):
        return {money: text}
    if "units" in fields and re.fullmatch(r"\d{1,4}", text):
        return {"units": text}
    return _codes(text, fields)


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


def _read_line(
    cells: list[Cell], columns: list[_Column], page: int, known: Identity, first: bool
) -> tuple[list[tuple[str, str]], list[Word], set[str]]:
    """The values, the words to send and the missed fields of one line of a row."""
    values: list[tuple[str, str]] = []
    words: list[Word] = []
    missed: set[str] = set()
    for cell in cells:
        column = _column_of(cell, columns)
        fields = set()
        if column:
            fields = set(column.fields if first else column.below or column.fields)
            if not first and column.below:
                fields |= set(column.fields) - set(_MONEY_FIELDS)
        kept = redact(Line(page, cell.words), known).words
        text = " ".join(word.text for word in kept)
        found = _typed(text, fields)
        aligned = column is not None and abs(cell.x0 - column.x0) <= ALIGNED
        if not found and first and "description" in fields and aligned:
            code, _, rest = text.partition(" ")
            if CODE.fullmatch(code) and not code.isdigit() and rest:
                found = {"code": code, "description": rest}
            elif UNREADABLE not in text and not _typed(text, {"date", "time", "billed", "units"}):
                found = {"description": text}
        if found:
            values += found.items()
            words += kept
        else:
            missed |= _missed(cell.text)
            # On a line that continues a row, loose words are likely more description.
            text_column = column is not None and "description" in column.fields
            if (text_column or not first) and re.search(r"[^\W\d_]{2}", DATE.sub("", cell.text)):
                missed.add("description")
    return values, words, missed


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


class TableText:
    """The only text a model may be given. Only `prepare` can create one."""

    def __init__(self, lines: list[Line], _key: object) -> None:
        if _key is not _KEY:
            raise TypeError("TableText comes only from prepare()")
        self.lines = lines  # Lines that are not sent are empty.

    def numbered(self) -> str:
        """Numbered lines that keep the column layout."""
        result = []
        for number, line in enumerate(self.lines, start=1):
            row = ""
            for word in line.words:
                column = round(word.x0 / POINTS_PER_CHARACTER)
                row += " " * max(column - len(row), 1 if row else 0) + word.text
            result.append(f"{number}|{row}")
        return "\n".join(result)

    def __repr__(self) -> str:
        return f"TableText({len(self.lines)} lines)"


_KEY = object()


@dataclass(frozen=True)
class Prepared:
    header: Header
    text: TableText | None  # None when the table could not be recognised: send nothing.
    charges: tuple[Row, ...]
    totals: dict[str, Total]  # "charges", "adjustments", "insurancePaid", "patientDue".
    unclear_totals: frozenset[str]  # Totals printed with two different amounts.
    unread: tuple[int, ...]  # Lines with an amount that belong to no row or total.
    month_first: bool

    @property
    def rows(self) -> frozenset[int]:
        """Line numbers, from 1, that each print one charge."""
        return frozenset(row.number for row in self.charges)


class _Table:
    """Walks the lines of a document, keeping the state of the table being read."""

    def __init__(self, lines: list[Line], known: Identity) -> None:
        self.known = known
        self.sent: list[tuple[Word, ...]] = [() for _ in lines]
        self.rows: list[_Open] = []
        self.totals: dict[str, set[str]] = {}
        self.total_at: dict[str, Total] = {}
        self.unread: list[int] = []
        self.page = 0
        self.columns: list[_Column] | None = None  # None outside a table.
        self.heading_at = -2
        self.last_y = 0.0
        self.day: tuple[str, int] | None = None  # A date heading and its line.
        self.row: _Open | None = None
        self.closed_page = 0  # A page on which a total has ended a table.
        self.seen_heading = False

    def read(self, index: int, line: Line, cells: list[Cell], before: str) -> None:
        y = line.words[0].y0
        if line.page != self.page:
            self.page, self.columns, self.row = line.page, None, None
        if self.columns and y - self.last_y > ROW_GAP:
            self.columns = self.row = None

        columns = _heading(cells)
        # A list of payments can be headed like charges.
        titled = "payment" in before.casefold() and not amounts(before)
        if columns and not titled:
            coded = any("code" in column.fields for column in columns)
            if self.closed_page != line.page or coded:
                self.columns, self.heading_at, self.last_y = columns, index, y
                self.day = self.row = None
                self.seen_heading = True
                self.sent[index] = tuple(
                    word
                    for cell in cells
                    if _HEADINGS.get(_plain(cell.text))
                    for word in cell.words
                )
                return
        if self.columns and self.heading_at == index - 1 and y - self.last_y <= HEADING_PITCH:
            if _stacked(self.columns, cells):
                self.heading_at, self.last_y = index, y
                self.sent[index] = line.words
                return
        if _SUBTOTAL.search(line.text):
            self.row = None
            self.last_y = y
            return
        if self.columns and self._row_starts(index, line, cells):
            return
        if found := _totals(cells):
            for kind, amount, words in found:
                self.totals.setdefault(kind, set()).add(amount)
                self.total_at[kind] = Total(
                    amount,
                    line.page,
                    min(w.x0 for w in words),
                    min(w.y0 for w in words),
                    max(w.x1 for w in words),
                    max(w.y1 for w in words),
                )
            if self.rows and self.columns:
                self.columns, self.closed_page = None, line.page
            self.row = None
            return
        if self.columns and self._date_heading(index, line):
            return
        if self.columns and self.row and y - self.last_y <= LINE_PITCH:
            self._continue(index, line, cells)
            return
        self.row = None
        if DATE.search(line.text):
            self.day = None  # A date that is not understood ends the one above.
        if amounts(line.text) and (
            self.columns or (self.seen_heading and {"code", "date"} & _missed(line.text))
        ):
            self.unread.append(index + 1)

    def _row_starts(self, index: int, line: Line, cells: list[Cell]) -> bool:
        values, words, missed = _read_line(cells, self.columns or [], line.page, self.known, True)
        names = {name for name, _ in values}
        has_day = self.day is not None
        if "billed" not in names or not (
            {"date", "code", "units"} & names or ("description" in names and has_day)
        ):
            return False
        # "Total for ..." under a description column is not a charge, and may name someone.
        first = _plain(cells[0].text)
        if first in _TOTAL_LABELS or (not {"date", "code"} & names and _SUMS_UP.search(line.text)):
            return False
        if "date" in names:
            missed = missed - {"date"}  # Another column's date, such as a birth date.
        row = _Open(index + 1, [index + 1], unread=missed - {"amount"})
        for name, value in values:
            row.add(name, value)
        if self.day and "date" not in row.values and "date" not in row.unread:
            row.values["date"], row.headed = self.day[0], True
        self.rows.append(row)
        self.row, self.last_y = row, line.words[0].y0
        self.sent[index] = tuple(words)
        return True

    def _date_heading(self, index: int, line: Line) -> bool:
        if not _lone_date(line.text):
            return False
        found = DATE.search(line.text)
        if not found:
            return False
        value = " ".join(line.text[found.start() : found.end()].split())
        dated = [c for c in self.columns or [] if "date" in c.fields]
        # A row printed on two lines can have its date on the second.
        if (
            self.row
            and "date" not in self.row.values
            and line.words[0].y0 - self.last_y < HEADING_PITCH
            and any(line.words[0].x0 < c.x1 and line.words[-1].x1 > c.x0 for c in dated)
        ):
            return False
        self.day, self.row, self.last_y = (value, index), None, line.words[0].y0
        words = line.words
        self.sent[index] = redact(
            Line(
                line.page,
                (Word(value, words[0].x0, words[0].y0, words[-1].x1, words[-1].y1),),
            ),
            self.known,
        ).words
        return True

    def _continue(self, index: int, line: Line, cells: list[Cell]) -> None:
        if not self.row:
            return
        columns = self.columns or []
        values, words, missed = _read_line(cells, columns, line.page, self.known, False)
        if any(name == "billed" and name in self.row.values for name, _ in values):
            # A second charge amount: another charge that could not be read.
            self.unread.append(index + 1)
            self.row = None
            return
        if "date" in missed:
            self.day = None  # It may be the heading of the rows that follow.
            if self.row.headed:
                missed = missed - {"date"}
        self.row.unread |= missed - {"amount"}
        for name, value in values:
            self.row.add(name, value)
        if words:
            self.row.lines.append(index + 1)
            self.sent[index] = tuple(words)
        elif "amount" in missed:
            self.unread.append(index + 1)
        self.last_y = line.words[0].y0


def prepare(lines: list[Line]) -> Prepared:
    cells = split(lines)
    month_first = not is_day_first(" ".join(line.text for line in lines))
    header, numbers = read_header(cells, month_first=month_first)
    table = _Table(lines, identity(cells, numbers))
    for index, line in enumerate(lines):
        table.read(index, line, cells[index], lines[index - 1].text if index else "")

    totals = {k: table.total_at[k] for k, seen in table.totals.items() if len(seen) == 1}
    unclear = frozenset(k for k, seen in table.totals.items() if len(seen) > 1)
    charges = tuple(row.close() for row in table.rows)
    text = TableText(
        [Line(line.page, words) for line, words in zip(lines, table.sent, strict=True)], _KEY
    )
    if not charges:
        # A bill without a charge table has totals and no other amounts.
        other = any(
            amounts(line.text) and not _totals(row) for line, row in zip(lines, cells, strict=True)
        )
        if table.seen_heading or other or not totals:
            return Prepared(header, None, (), {}, unclear, (), month_first)
    return Prepared(header, text, charges, totals, unclear, tuple(table.unread), month_first)


def _to_json(prepared: Prepared) -> dict[str, object]:
    header = asdict(prepared.header)
    if header["statement_date"]:
        header["statement_date"] = header["statement_date"].isoformat()
    lines = None
    if prepared.text:
        lines = [
            [line.page, [[w.text, w.x0, w.y0, w.x1, w.y1] for w in line.words]]
            for line in prepared.text.lines
        ]
    return {
        "header": header,
        "lines": lines,
        "charges": [
            [row.number, row.lines, row.values, sorted(row.unread)] for row in prepared.charges
        ],
        "totals": {kind: asdict(total) for kind, total in prepared.totals.items()},
        "unclear_totals": sorted(prepared.unclear_totals),
        "unread": prepared.unread,
        "month_first": prepared.month_first,
    }


def prepare_pdf(data: bytes, *, timeout: float = TIMEOUT_SECONDS) -> Prepared:
    """`prepare` for the bytes of a PDF, inside the limits."""
    result = run_limited("medbill_ai.table", data, timeout)
    header = result["header"]
    if header["statement_date"]:
        header["statement_date"] = date.fromisoformat(header["statement_date"])
    text = None
    if result["lines"] is not None:
        text = TableText(
            [Line(page, tuple(Word(*word) for word in words)) for page, words in result["lines"]],
            _KEY,
        )
    return Prepared(
        Header(**header),
        text,
        tuple(Row(n, tuple(at), values, frozenset(u)) for n, at, values, u in result["charges"]),
        {kind: Total(**total) for kind, total in result["totals"].items()},
        frozenset(result["unclear_totals"]),
        tuple(result["unread"]),
        result["month_first"],
    )


if __name__ == "__main__":
    child_main(lambda lines: _to_json(prepare(lines)))
