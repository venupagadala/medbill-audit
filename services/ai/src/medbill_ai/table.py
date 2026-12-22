"""Decide what may be sent to a model: the charge table and the totals, nothing else.

Lines are chosen by their structure. Every other line is sent empty, so that line
numbers stay the same. When no table can be told apart, nothing is sent.

Reading and choosing run in a child process, within a time and a memory limit:
this module run as a script takes PDF bytes on standard input and writes JSON.
"""

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import date

from medbill_ai.header import Header, read_header
from medbill_ai.layout import Cell, split
from medbill_ai.mask import IDENTITY_LABELS, Identity, identity, redact
from medbill_ai.pdf import TIMEOUT_SECONDS, Line, Word, child_main, run_limited
from medbill_ai.values import (
    CLOCK,
    CODE,
    DATE,
    MODIFIER,
    MONEY,
    amounts,
    cents_of,
    is_day_first,
    tokens,
)

POINTS_PER_CHARACTER = 4.5
ABOVE_LINES = 4  # How far above the first row its headings may sit.
ROW_GAP = 72  # A line without a code this far below the last row is not another row.
WRAP_GAP = 14  # A wrapped description sits closer than the next row would.
BLOCK_EDGE = 6  # How far the right edges of a block of totals may differ.
LINE_PITCH = 24  # Points between a row and a line that continues it.
SHORT_WORDS = 8
COLUMN_POINTS = 12

_COLUMN = re.compile(
    r"\b(?:date|dos|day|services?|description|detail|item|charges?|chg|amount|amt|fee|price|cost"
    r"|total|units?|un|qty|quantity|volume|count|code|cpt|hcpcs|proc|billed|charged|allowed"
    r"|paid|pay|owe|balance|time)\b",
    re.IGNORECASE,
)
_MONEY_COLUMN = re.compile(
    r"\b(?:charges?|chg|charged|amount|amt|fee|price|cost|total|billed|allowed|paid|pay|owe)\b",
    re.IGNORECASE,
)
_TOTAL_WORDS = re.compile(
    r"total|balance|due\b|\bpay|paid|adj|discount|insur|pmt|write|responsib|owe|reduction"
    r"|allowance|credit|receipt|saving|coverage|share|\bsum\b|deduct|copay|coins|billed"
    r"|gross|net\b|your part|left for|cost of|all services|^\W*(?:charges|fees)\W*$",
    re.IGNORECASE,
)
_TOTAL_START = re.compile(
    r"^\W*(?:sub-?total|total|balance|amount|payments?|please pay|pay)\b", re.IGNORECASE
)
_SUBTOTAL = re.compile(r"^\W*sub-?total\b", re.IGNORECASE)
_HEADER_LABEL = re.compile(
    r"(?<![\w-])(?:account|acct|a/c|claim|statement date|bill date|provider)(?![ \t]*balance)"
    r"[^:]{0,12}[:#]",
    re.IGNORECASE,
)


_LABEL_WORDS = frozenset(
    "a all amount and are by care cost current due for from gross insurance insurer is left net "
    "of on patient payer payers payment payments plan please responsible sum the third party this "
    "rate to was what you your".split()
)
# What may stand beside an amount without being its label.
_AMOUNT_WORDS = frozenset({"", "-", "$", "cr", "dr", "less", "minus", "usd"})


def _is_vocabulary(word: str) -> bool:
    """A word that billing uses, and so not someone's name."""
    return bool(
        word.casefold() in _LABEL_WORDS or _COLUMN.fullmatch(word) or _TOTAL_WORDS.search(word)
    )


def _may_be_name(word: str) -> bool:
    bare = word.strip(".,:;'()")
    return bare.istitle() and not _is_vocabulary(bare)


def _unnamed(words: tuple[Word, ...]) -> tuple[Word, ...]:
    """A total's label without capitalised words that could name someone."""
    return words[:1] + tuple(
        replace(word, text="[NAME]") if _may_be_name(word.text) else word for word in words[1:]
    )


def _labelled(text: str) -> bool:
    return bool(IDENTITY_LABELS.search(text) or _HEADER_LABEL.search(text))


@dataclass(frozen=True)
class _Facts:
    """What the layout says about one line."""

    text: str
    cells: list[Cell]
    money: bool
    date: bool
    code: bool

    @property
    def total(self) -> bool:
        """A label and an amount, such as a balance or a payment."""
        found = amounts(self.text)
        if not found or self.code:
            return False
        label = DATE.sub(" ; ", self.text)
        label = label[: found[0].start()]
        if len(label.split()) > SHORT_WORDS or not _TOTAL_WORDS.search(label):
            return False
        return not self.date or bool(_TOTAL_START.search(self.text))

    @property
    def heading(self) -> bool:
        """The titles of a table's columns, money among them."""
        if self.money or any(c.isdigit() for c in self.text):
            return False
        named = len(_COLUMN.findall(self.text))
        if not _MONEY_COLUMN.search(self.text) or named < 2 or _labelled(self.text):
            return False
        return len(self.cells) >= 3 or (named >= 3 and named * 2 >= len(self.text.split()))


def _facts(line: Line, cells: list[Cell]) -> _Facts:
    text = line.text
    code = any(CODE.fullmatch(w) and not w.isdigit() for w in tokens(text))
    return _Facts(text, cells, bool(amounts(text)), bool(DATE.search(text)), code)


def _labels_a_total(line: _Facts) -> bool:
    """A short label and one amount, with nothing that makes it a charge."""
    found = amounts(line.text)
    if len(found) != 1 or line.code or line.date or _labelled(line.text):
        return False
    label = line.text[: found[0].start()].split()
    # Two capitalised words that billing does not use may be a person's name.
    unknown = sum(_may_be_name(word) for word in label)
    return 0 < len(label) <= SHORT_WORDS and unknown < 2


def _column_sums(facts: list[_Facts]) -> set[int]:
    """The sum of each amount column, counted from the right, over dated or coded lines."""
    columns: list[list[int]] = []
    for line in facts:
        if (line.date or line.code) and not line.total and len(line.cells) > 1:
            for position, found in enumerate(reversed(amounts(line.text))):
                if position == len(columns):
                    columns.append([])
                columns[position].append(abs(cents_of(found) or 0))
    return {sum(column) for column in columns}


def _totals(facts: list[_Facts], lines: list[Line]) -> set[int]:
    """Lines that total the bill, by their words or by where and what they are.

    Labelled amounts stacked in one column are all totals when one of them is the
    sum of the charges, whatever the labels say.
    """
    totals = {i for i, line in enumerate(facts) if line.total and not _labelled(line.text)}
    blocks: list[list[int]] = []
    for index, line in enumerate(facts):
        if not _labels_a_total(line):
            continue
        previous = blocks[-1][-1] if blocks else None
        if (
            previous == index - 1
            and lines[previous].page == lines[index].page
            and lines[index].words[0].y0 - lines[previous].words[0].y0 <= LINE_PITCH * 1.5
            and abs(lines[index].words[-1].x1 - lines[previous].words[-1].x1) <= BLOCK_EDGE
        ):
            blocks[-1].append(index)
        else:
            blocks.append([index])
    sums = _column_sums(facts)
    for block in blocks:
        if any(abs(cents_of(amounts(facts[i].text)[0]) or 0) in sums for i in block):
            totals.update(block)
    return totals


def _rows(facts: list[_Facts], lines: list[Line], totals: set[int]) -> set[int]:
    """Indexes of the lines that each print one charge."""
    rows: set[int] = set()
    page_with_heading = closed_page = 0
    last: Line | None = None
    # A header line can hold a date and an amount, so nothing above the first heading counts.
    start = next((index for index, line in enumerate(facts) if line.heading), 0)
    # Where the cells of charges with a code or a date begin.
    columns_at = [
        cell.x0
        for i, line in enumerate(facts[start:], start)
        if line.money and (line.code or line.date) and i not in totals and not line.total
        for cell in line.cells
    ]
    for index, line in enumerate(facts[start:], start):
        page = lines[index].page
        if line.heading:
            page_with_heading, closed_page = page, 0
        if index in totals and last and last.page == page and not _SUBTOTAL.search(line.text):
            closed_page = page
        if (
            not line.money
            or index in totals
            or line.total
            or _SUBTOTAL.search(line.text)
            or _labelled(line.text)
        ):
            continue
        # After the totals, or far below the table, only a code makes a line a charge.
        far = bool(
            last and last.page == page and lines[index].words[0].y0 - last.words[0].y0 > ROW_GAP
        )
        if not line.code and (closed_page == page or far):
            continue
        columns = len(line.cells) > 1
        dated = line.date or line.code
        # Without either, it has to start where those charges have a column.
        x0 = line.cells[0].x0
        if not dated and columns_at and all(abs(x0 - x) > COLUMN_POINTS for x in columns_at):
            continue
        if (page_with_heading == page and (columns or dated)) or (columns and dated):
            rows.add(index)
            last = lines[index]
    return rows


def _short(line: _Facts) -> bool:
    return (
        len(line.cells) == 1
        and len(line.text.split()) <= SHORT_WORDS
        and not any(c.isdigit() or c == ":" for c in line.text)
    )


def _values_only(text: str) -> bool:
    """Codes, times, dates and amounts, such as the second line of a stacked row."""
    rest = MONEY.sub(" ", CLOCK.sub(" ", DATE.sub(" ", text)))
    return all(
        CODE.fullmatch(word) or MODIFIER.fullmatch(word) or word.upper() in ("AM", "PM", "USD")
        for word in tokens(rest)
    )


def _section(facts: list[_Facts], lines: list[Line], index: int, columns: list[float]) -> bool:
    """A short line under a column that is known to be part of the table.

    A person's name can sit in the same place, so one of these must hold: every
    word is billing vocabulary, a subtotal line repeats it, or it wraps the text
    of the line above.
    """
    line = facts[index]
    if not _short(line) or not any(abs(line.cells[0].x0 - x) <= COLUMN_POINTS for x in columns):
        return False
    words = [word.strip(".,:;()'") for word in line.text.split()]
    if all(_is_vocabulary(word) for word in words):
        return True
    named = re.compile(rf"(?<!\w){re.escape(line.text)}(?!\w)", re.IGNORECASE)
    if any(_SUBTOTAL.search(other.text) and named.search(other.text) for other in facts):
        return True
    wraps = index > 0 and lines[index].words[0].y0 - lines[index - 1].words[0].y0 < WRAP_GAP
    return wraps and line.text[0].islower()


def _lone_date(text: str) -> bool:
    rest = DATE.sub("", text)
    return bool(DATE.search(text)) and not re.sub(r"(?i)date|of|service|\W", "", rest)


def _titles(line: _Facts, first_row: _Facts) -> bool:
    """A line of column titles that sit over the columns of the first row."""
    return (
        len(line.cells) >= 3
        and bool(_COLUMN.search(line.text))
        and not any(c.isdigit() or c == ":" for c in line.text)
        and all(
            any(
                cell.x0 <= other.words[-1].x1 + COLUMN_POINTS
                and cell.words[-1].x1 >= other.x0 - COLUMN_POINTS
                for other in first_row.cells
            )
            for cell in line.cells
        )
    )


def _above(
    facts: list[_Facts], lines: list[Line], first: int, plain: Callable[[int], bool]
) -> set[int]:
    """The column headings over the first row, and what lies between them and it.

    Without a heading, only a date printed on its own is taken: any other line up
    there may be part of the page's header.
    """
    found: set[int] = set()
    between: set[int] = set()
    columns = [cell.x0 for cell in facts[first].cells]
    headed = False
    for index in range(first - 1, max(first - 1 - ABOVE_LINES, -1), -1):
        line = facts[index]
        if lines[index].page != lines[first].page or not plain(index):
            break
        if line.heading or _titles(line, facts[first]):
            columns += [cell.x0 for cell in line.cells]
            found |= {i for i in between if _section(facts, lines, i, columns)} | {index}
            headed = True
        elif headed:
            break
        elif _lone_date(line.text):
            found.add(index)
        elif _short(line):
            between.add(index)
        else:
            break
    return found


def _table(facts: list[_Facts], lines: list[Line], rows: set[int], known: Identity) -> set[int]:
    """The rows with their headings, section headings and continuation lines."""
    table = set(rows)

    def plain(index: int) -> bool:
        text = facts[index].text
        header = _labelled(text) and not _SUBTOTAL.search(text)
        return not header and not known.found_in(text)

    for page in {lines[i].page for i in rows}:
        on_page = sorted(i for i in rows if lines[i].page == page)
        first, last = on_page[0], on_page[-1]
        above = _above(facts, lines, first, plain)
        columns = [cell.x0 for i in {*on_page, *above} for cell in facts[i].cells]

        for index in range(first, last):
            line = facts[index]
            if plain(index) and (
                _values_only(line.text)
                or _SUBTOTAL.search(line.text)
                or line.heading
                or _lone_date(line.text)
                or _section(facts, lines, index, columns)
            ):
                table.add(index)
        table.update(above)
        # Lines that finish the last row.
        previous = last
        for index in range(last + 1, len(lines)):
            line = facts[index]
            gap = lines[index].words[0].y0 - lines[previous].words[0].y0
            if lines[index].page != page or gap > LINE_PITCH or line.total or not plain(index):
                break
            if not _values_only(line.text):
                break
            table.add(index)
            previous = index
    return table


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
    rows: frozenset[int]  # Line numbers, from 1, that each print one charge.
    month_first: bool

    def date_heading(self, number: int) -> int | None:
        """The nearest line above that prints only a date."""
        lines = self.text.lines if self.text else []
        for above in range(number - 1, 0, -1):
            if _lone_date(lines[above - 1].text):
                return above
        return None


def _label_and_amount(cells: list[Cell]) -> tuple[Word, ...]:
    """A total's own cells: another column may share the line."""
    last = max(i for i, cell in enumerate(cells) if amounts(cell.text))
    text = cells[last].text
    # "727.96 USD" and "less 4.37" are amounts alone; their label is the cell before.
    before = tokens(text[: amounts(text)[0].start()])
    alone = all(word.casefold().strip(".:()") in _AMOUNT_WORDS for word in before)
    first = max(last - 1, 0) if alone else last
    return tuple(word for cell in cells[first:] for word in cell.words)


def prepare(lines: list[Line]) -> Prepared:
    cells = split(lines)
    month_first = not is_day_first(" ".join(line.text for line in lines))
    header, numbers = read_header(cells, month_first=month_first)
    known = identity(cells, numbers)
    facts = [_facts(line, row) for line, row in zip(lines, cells, strict=True)]
    totals = _totals(facts, lines)
    rows = _rows(facts, lines, totals)

    if not rows:
        # Signs of a table that was not understood, as against a bill without one.
        charged = [f for f in facts if f.money and not f.total]
        hidden = (
            any(f.heading for f in facts)
            or any(f.code for f in charged)
            or sum(f.date for f in charged) > 1
        )
        if hidden or not totals:
            return Prepared(header, None, frozenset(), month_first)

    sent = _table(facts, lines, rows, known) | totals
    result = []
    for index, line in enumerate(lines):
        if index not in sent:
            line = replace(line, words=())
        elif index in totals:
            line = replace(line, words=_unnamed(_label_and_amount(cells[index])))
        elif _SUBTOTAL.search(line.text):
            line = replace(line, words=_unnamed(line.words))
        result.append(redact(line, known) if line.words else line)
    found = frozenset(i + 1 for i in rows)
    return Prepared(header, TableText(result, _KEY), found, month_first)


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
        "rows": sorted(prepared.rows),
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
    return Prepared(Header(**header), text, frozenset(result["rows"]), result["month_first"])


if __name__ == "__main__":
    child_main(lambda lines: _to_json(prepare(lines)))
