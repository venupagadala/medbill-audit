"""Find the personal details in a document and remove them from text.

This is the second layer. The first is that only the charge table and the totals
are ever sent; see `table`. Here, identity values found anywhere in the document
are removed from those lines, with the usual patterns for contact details and
identifiers.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import date

from medbill_ai.layout import BELOW_POINTS, COLUMN_SLACK, Rows, labelled
from medbill_ai.pdf import Line
from medbill_ai.values import DATE, amounts, dates


def _label(kind: str, strong: str, weak: str = "") -> str:
    """A strong label needs no colon. A weak one needs one, unless it is the whole cell."""
    options = [rf"(?:{strong})(?![\w-])[ \t]*[:#]?"] if strong else []
    if weak:
        options.append(rf"(?:{weak})[ \t]*[:#]|^(?:{weak})[ \t]*$")
    return f"(?P<{kind}>{'|'.join(options)})"


_NUMBER = r"[ \t]*(?:number|num\b|no\b\.?|#|id\b|reference|ref\b\.?)"
IDENTITY_LABELS = re.compile(
    r"(?<![\w-])(?:"
    + "|".join(
        [
            _label(
                "ID",
                rf"(?:member|subscriber|policy|group|patient|insurance){_NUMBER}|mrn|ssn"
                rf"|medical record(?:{_NUMBER})?|social security(?:{_NUMBER})?",
                r"mbr|membership|member id|id",
            ),
            _label("DOB", r"date of birth|birth[ \t]?(?:date|day)|d\.?o\.?b\.?", "born|bd"),
            _label(
                "ADDRESS",
                r"(?:patient|mailing|home|billing|street)[ \t]address",
                "address",
            ),
            _label(
                "NAME",
                r"(?:patient|member|guarantor|subscriber|insured)(?:'s)?[ \t]name"
                r"|responsible party|bill to|prepared for|covered person",
                r"patient|guarantor|subscriber|insured|policy[ \t]?holder|beneficiary"
                r"|dependent|attention|member|pt|(?<![^\n])name",
            ),
        ]
    )
    + ")",
    re.IGNORECASE,
)

_SUFFIX = (
    "street|st|avenue|ave|road|rd|boulevard|blvd|lane|ln|drive|dr|court|way|place|pl|terrace"
    "|circle|cir|highway|hwy|parkway|pkwy|trail|loop"
)
_SUFFIXES = (
    "|".join(f"{word.title()}|{word.upper()}" for word in _SUFFIX.split("|")) + r"|Ct|CT(?=,|$)"
)
# Street names are capitalised, which keeps "3 way" and "1 unit" in a description.
_STREET_NAME = r"(?:[A-Z][\w'.-]*|\d+(?:st|nd|rd|th|ST|ND|RD|TH))"
_STREET = (
    rf"(?<![\w/.-])\d{{1,6}}[ \t]+(?:{_STREET_NAME}[ \t]+){{1,4}}?(?:{_SUFFIXES})\b\.?"
    r"(?:,?[ \t]*(?:Apt|APT|Unit|UNIT|Suite|SUITE|Ste|STE|#)\.?[ \t]*[\w-]+)?"
    r"|\b[Pp]\.?[ \t]?[Oo]\.?[ \t](?:Box|BOX)[ \t]+\d+"
)
_CITY = (
    r"(?:[A-Za-z][A-Za-z.'-]*[ \t]){0,3}[A-Za-z][A-Za-z.'-]*,?[ \t]*\b[A-Z]{2}[ \t]+"
    r"\d{5}(?:-\d{4})?\b"
)
ADDRESS_PATTERNS = [re.compile(_STREET), re.compile(_CITY)]
_HONORIFIC = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.[ \t]+[A-Z][\w'-]+(?:[ \t]+[A-Z][\w'-]+)*|(?<=\bDear )[^,:]+"
)
PATTERNS = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE", re.compile(r"(?<![\w$])(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]\d{4}\b")),
    *(("ADDRESS", pattern) for pattern in ADDRESS_PATTERNS),
    ("NAME", _HONORIFIC),
    # Any long run of digits that is not an amount of money. Dates are spared below.
    ("ID", re.compile(r"(?<![\w$,.-])(?=[A-Za-z-]*(?:\d-?){6})[A-Za-z0-9-]+(?![\w,]|\.\d)")),
]

# Words that stay even when they are also part of a name or an address.
_COMMON = frozenset(
    "amount and bill charge charges center clinic code date description emergency for health "
    "hospital medical patient plan provider service statement the time total visit test care "
    "room lab unit drug".split()
)
_STREET_WORDS = frozenset(_SUFFIX.split("|")) | {"apt", "unit", "suite", "ste", "box", "north"}
_ORGANISATION = re.compile(r"hospital|medical|clinic|health|center|centre", re.IGNORECASE)
BLOCK_LINES = 4  # How many lines of a mailing block may stand above its street.
_WORD = re.compile(r"[^\W\d_]+")


def _bare(word: str) -> str:
    return "".join(c for c in word.casefold() if c.isalnum())


@dataclass
class Identity:
    """What the document says about the person. It never leaves the process."""

    words: dict[str, str] = field(default_factory=dict)  # A name or address word to its kind.
    numbers: set[str] = field(default_factory=set)  # Identifiers, letters and digits only.
    birth: set[date] = field(default_factory=set)

    def add(self, kind: str, value: str) -> None:
        if kind == "DOB":
            self.birth.update(dates(value))
            return
        if kind == "ID" or (kind != "ADDRESS" and any(c.isdigit() for c in value)):
            for part in value.split():
                if len(bare := _bare(part)) >= 4 and any(c.isdigit() for c in bare):
                    self.numbers.add(bare)
            return
        for part in _WORD.findall(value):
            word = part.casefold()
            minimum = 2 if kind == "NAME" else 4
            if len(word) >= minimum and word not in _COMMON | _STREET_WORDS:
                self.words[word] = kind
        if kind == "ADDRESS":
            self.numbers.update(re.findall(r"\b\d{4,}\b", value))

    def found_in(self, text: str) -> str | None:
        """The kind of identity value that `text` holds, if any."""
        for part in _WORD.findall(text):
            if kind := self.words.get(part.casefold()):
                return kind
        # The digits of an amount can match a postcode by chance.
        bare = "" if amounts(text) else _bare(text)
        if any(number in bare for number in self.numbers):
            return "ID"
        if self.birth.intersection(dates(text)):
            return "DOB"
        return None


def identity(rows: Rows, account_numbers: list[str]) -> Identity:
    found = Identity()
    for number in account_numbers:
        found.add("ID", number)
    for kind, value, inline in labelled(rows, IDENTITY_LABELS):
        # A neighbour of a label is taken only if it could be that kind of value.
        digits = any(c.isdigit() for c in value)
        if not inline and ("$" in value or (kind != "ADDRESS" and (kind == "NAME") == digits)):
            continue
        found.add(kind, value)
    for row in rows:
        for cell in row:
            for pattern in ADDRESS_PATTERNS:
                for match in pattern.finditer(cell.text):
                    found.add("ADDRESS", match[0])
            for match in _HONORIFIC.finditer(cell.text):
                found.add("NAME", match[0].split(".", 1)[-1])
    # An unlabelled mailing block: what stands above a street or a town is part of it.
    places = [(n, c) for n, row in enumerate(rows) for c in row if _is_place(c.text)]
    for at, place in places:
        under = place
        for row in reversed(rows[max(at - BLOCK_LINES, 0) : at]):
            above = [
                c
                for c in row
                if abs(c.x0 - under.x0) <= COLUMN_SLACK and 0 < under.y0 - c.y0 <= BELOW_POINTS
            ]
            if not above or ":" in above[0].text.removeprefix("c/o"):
                break
            under = above[0]
            text = under.text
            if _is_place(text) or _ORGANISATION.search(text) or amounts(text):
                continue
            if len(text.split()) <= 5:
                digits = any(c.isdigit() for c in text)
                found.add("ADDRESS" if digits else "NAME", text.removeprefix("c/o"))
    return found


def _is_place(text: str) -> bool:
    return any(pattern.search(text) for pattern in ADDRESS_PATTERNS)


def redact(line: Line, known: Identity) -> Line:
    """The line with identity values and identifiers replaced by their kind."""
    text = line.text
    spared = [match.span() for match in DATE.finditer(text)]
    spans = [
        (match.start(), match.end(), kind)
        for kind, pattern in PATTERNS
        for match in pattern.finditer(text)
        if kind not in ("ID", "PHONE")
        or not any(match.start() < end and start < match.end() for start, end in spared)
    ]
    spans += [
        (*match.span(), "DOB")
        for match in DATE.finditer(text)
        if known.birth.intersection(dates(match[0]))
    ]
    words = []
    start = 0
    previous = None
    for word in line.words:
        end = start + len(word.text)
        kind = next((k for a, b, k in spans if a < end and start < b), None)
        kind = kind or known.found_in(word.text)
        start = end + 1
        if kind is None:
            words.append(word)
        elif kind != previous:
            words.append(replace(word, text=f"[{kind}]"))
        previous = kind
    return replace(line, words=tuple(words))
