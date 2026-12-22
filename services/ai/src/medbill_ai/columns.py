"""What a column of a charge table is, by its heading, and what a model may be asked.

Nothing from a document is sent except words that are also in `WORDS` below, the
kind of each column and comparisons between columns.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from medbill_ai.values import MONEY, cents_of

# General billing words. A heading word outside this list is sent as UNKNOWN.
WORDS = frozenset(
    "adj adjustment adjustments allowable allowance allowed amount amt approved at balance benefit "
    "benefits bill billed billing charge charged charges chg clock code coinsurance contract copay "
    "copayment cost count covered cpt date day deductible department desc description detail "
    "discount dos due extended fee gross hcpcs how insurance insured insurer item liability line "
    "list many member mod modifier mods negotiated net network no not number of off owe owed owes "
    "paid patient pay payment payments pays place plan portion price proc procedure provider qty "
    "quantity rate reduction responsibility rev revenue savings service services share "
    "standard submitted subscriber svc time total type unit units volume we what write you "
    "your".split()
)
UNKNOWN = "?"
MAX_COLUMNS = 30  # Of one table.
MAX_QUESTION_CHARS = 4_000


def _named(**fields: str) -> dict[str, str]:
    return {title: field for field, titles in fields.items() for title in titles.split("|")}


# Headings that name their field. Any other heading leaves the column to be asked about.
_HEADINGS = _named(
    date="date|dos|svc date|service date|date of service|date of care|care date|day|when"
    "|posted for",
    time="time|at|clock|service time|svc time",
    code="code|cpt|cpt code|hcpcs|cpt/hcpcs|proc code|procedure code|charge code|internal code"
    "|hcode|cpx|ref",
    modifiers="mod|mods|modifier|md|flag",
    units="units|unit|un|qty|quantity|ct|count|volume|times|how many",
    billed="charge|charges|amount|chg|total|total charge|total charges|charge amount"
    "|extended amount|billed|charged|amount billed|billed amount|provider billed|provider asked"
    "|price|fee|cost",
    discount="discount|adjustment|adjustments",
    allowed="allowed|allowed amount|plan rate",
    planPaid="plan paid|insurance paid|plan pays|paid by plan|we paid|plan's part",
    owes="you owe|you pay|you may owe|amount you owe|your part",
)
_DESCRIBES = re.compile(
    r"\b(?:description|desc|service|procedure|item|charge|care|detail|treatment|received)s?\b",
    re.IGNORECASE,
)
_NOT_DESCRIBES = re.compile(r"\b(?:date|dos|day|time|number|no|id|for)\b", re.IGNORECASE)
_PERSON = re.compile(
    r"\b(?:patient|member|name|insured|guarantor|provider|physician|doctor|attending|subscriber"
    r"|holder|client|customer|employee|resident|dependent|family|account|surgeon|nurse"
    r"|practitioner|clinician|person|beneficiary|policy|dob|d\.o\.b|born|bd|birth\s?date"
    r"|birthday|birth)(?:'?s)?\b",
    re.IGNORECASE,
)
_ROLE = frozenset("patient member insured subscriber you your".split())
_OWING = frozenset("owes owe share responsibility liability portion".split())


def _plain(title: str) -> str:
    return " ".join(title.split()).strip(" .:#*").casefold()


def names(title: str) -> frozenset[str]:
    """The fields a heading names."""
    plain = _plain(title)
    found = {_HEADINGS[part] for part in [plain, *plain.split(" / ")] if part in _HEADINGS}
    words = set(plain.replace("cost share", "share").split())
    if words & _ROLE and words & _OWING and words <= _ROLE | _OWING:
        found.add("owes")
    if _DESCRIBES.search(title) and not (about_a_person(title) or _NOT_DESCRIBES.search(title)):
        found.add("description")
    return frozenset(found)


def about_a_person(title: str) -> bool:
    return bool(_PERSON.search(title))


@dataclass(frozen=True)
class Column:
    """Cells of one kind in one column, on one line of its rows."""

    kind: str  # "date", "time", "code", "modifiers", "units", "amount" or "text".
    title: str  # The words over it. Only words in WORDS are ever sent.
    continued: bool  # On a line that continues a row.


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
_KINDS = {"modifiers": "modifier", "units": "whole number"}


def _sent_heading(title: str) -> str | None:
    """The heading as it may be sent, or None when no word of it is a listed one."""
    words = [word.strip(".,:;#*()").casefold() for word in title.replace("/", " / ").split()]
    safe = [word if word in WORDS or word == "/" else UNKNOWN for word in words]
    return " ".join(safe) if any(word in WORDS for word in safe) else None


def _size(cell: str) -> int:
    found = MONEY.fullmatch(cell)
    return abs(cents_of(found) or 0) if found else 0


def _facts(key: str, numbers: dict[str, int], rows: Sequence[dict[str, str]]) -> list[str]:
    """What code can say about a column without quoting it, from a fixed list."""
    table = key.split(".")[0]
    mine = [row for row in rows if any(cell.split(".")[0] == table for cell in row)]
    facts = ["filled in every row" if all(key in r for r in mine) else "not filled in every row"]
    if not key.endswith(".amount"):
        return facts
    for other, number in numbers.items():
        if other == key or not other.endswith(".amount") or other.split(".")[0] != table:
            continue
        pairs = [(_size(r[key]), _size(r[other])) for r in mine if key in r and other in r]
        if pairs and all(a == b for a, b in pairs):
            facts.append(f"always equal to column {number}")
        elif pairs and all(a <= b for a, b in pairs):
            facts.append(f"never larger than column {number}")
    return facts


def question(
    columns: dict[str, Column], rows: Sequence[dict[str, str]], asked: Sequence[str]
) -> tuple[TableText, dict[int, str]] | None:
    """What a model is asked about the columns `asked`, and its number for each.

    None when no column in question has a listed word over it, or the question
    would be too long.
    """
    numbers = {key: number for number, key in enumerate(columns, start=1)}
    wanted = {numbers[key]: key for key in asked if _sent_heading(columns[key].title)}
    if not wanted or len(numbers) > MAX_COLUMNS:
        return None
    lines = []
    for key, number in numbers.items():
        column = columns[key]
        heading = _sent_heading(column.title)
        shown = f'"{heading}"' if heading else "unknown heading"
        facts = "".join(f"; {fact}" for fact in _facts(key, numbers, rows))
        lines.append(f"Column {number}: {_KINDS.get(column.kind, column.kind)}; {shown}{facts}")
    lines.append(f"Identify: {', '.join(str(number) for number in wanted)}")
    text = "\n".join(lines)
    return (TableText(text, _KEY), wanted) if len(text) <= MAX_QUESTION_CHARS else None
