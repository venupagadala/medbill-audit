"""Read the header values locally, so that the header never has to be sent.

A value is returned only when the document gives exactly one. Otherwise it is
left for the user to confirm.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from medbill_ai.layout import Rows, labelled
from medbill_ai.pdf import UNREADABLE
from medbill_ai.values import DATE, dates

_END = r"(?![\w-])[ \t]*[:#]?"
_NUMBER = r"(?:[ \t]*(?:number|num\b|no\b\.?|#|id\b|reference|ref\b\.?))"
NAME_WORDS = 8


def _labels(**groups: str) -> re.Pattern[str]:
    parts = [f"(?P<{name}>(?:{words}){_END})" for name, words in groups.items()]
    return re.compile(rf"(?<![\w-])(?:{'|'.join(parts)})", re.IGNORECASE)


# `first` names the value outright; `second` is used only when there is no `first`.
_ACCOUNT = _labels(
    first=rf"(?:account|acct\.?|a/c){_NUMBER}?",
    second=rf"(?:visit|encounter|reference){_NUMBER}"
    r"|(?:visit|encounter|reference)(?=[ \t]*[:#])|reference|please quote",
)
_CLAIM = _labels(first=rf"claim{_NUMBER}?", second=rf"(?:determination|reference){_NUMBER}?")
_STATEMENT_DATE = _labels(
    first=r"(?:statement|bill|billing|invoice)[ \t]date|date of (?:statement|bill)",
    second=r"date printed|print date|printed|prepared|sent on|issued|issue date|date of issue"
    r"|as of|run date|report date|dated|written|sent",
)
_PROVIDER = _labels(first=r"provider[ \t]*:|facility[ \t]*:|billed by")
_PLAN = _labels(first=r"(?:health |insurance )?plan(?: name)?[ \t]*:|insurer[ \t]*:")

_NOT_PROVIDER = re.compile(
    r"plan|mutual|assurance|insur|benefits|record|department|office|billing", re.IGNORECASE
)
_ABOUT_A_PERSON = re.compile(
    r"\b(?:patient|member|resident|subscriber|insured|guarantor|dependent|beneficiary|holder"
    r"|attention|name|mrs?|ms|dob|born)\b",
    re.IGNORECASE,
)
# A label of the person's own number, not of the account or claim.
_THEIRS = re.compile(r"(?:member|subscriber|insured|group|policy)(?:'?s)?\W*$", re.IGNORECASE)
_PROVIDER_WORDS = re.compile(r"hospital|medical|clinic|health|center|centre", re.IGNORECASE)
_PLAN_WORDS = re.compile(r"plan|mutual|assurance|insurance|insurer|benefits", re.IGNORECASE)
_TITLE_WORDS = re.compile(
    r"statement|bill|summary|itemi[sz]|detail|charge|register|activity|your|explanation|claim",
    re.IGNORECASE,
)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9./-]*\d[A-Za-z0-9./-]*")


@dataclass(frozen=True)
class Header:
    provider: str | None
    plan: str | None
    account: str | None
    claim: str | None
    statement_date: date | None


def _identifier(value: str) -> str | None:
    words = value.split()
    if not words or DATE.fullmatch(words[0]):
        return None
    found = _ID.match(words[0])
    return found[0] if found else None


def _one[T](values: Iterable[T]) -> T | None:
    distinct = set(values)
    return distinct.pop() if len(distinct) == 1 else None


def _read[T](
    rows: Rows, labels: re.Pattern[str], parse: Callable[[str], T | None]
) -> tuple[T | None, list[T]]:
    """The single value under the strongest label that has one, and all values seen.

    When a `first` label is printed and its value cannot be read, a weaker label is
    not used instead of it.
    """
    seen: dict[tuple[str, bool], list[T]] = {}
    for kind, value, inline in labelled(rows, labels):
        if (parsed := parse(value)) is not None:
            seen.setdefault((kind, inline), []).append(parsed)
    order = (("first", True), ("first", False), ("second", True), ("second", False))
    named = any(kind == "first" for kind, _, _ in labelled(rows, labels))
    best = next((seen[key] for key in order if key in seen), [])
    if named and not any(kind == "first" for kind, _ in seen):
        best = []
    return _one(best), [value for values in seen.values() for value in values]


def _theirs(rows: Rows, labels: re.Pattern[str]) -> Rows:
    """The rows without the cells that label a number of the person's."""
    result = []
    for row in rows:
        kept = []
        for cell in row:
            found = labels.search(cell.text)
            before = cell.text[: found.start()] if found else ""
            patient = found and re.search(r"(?i)patient\W*$", before) and found["second"]
            if not (found and (_THEIRS.search(before) or patient)):
                kept.append(cell)
        result.append(kept)
    return result


def _name(value: str) -> str | None:
    plain = 0 < len(value.split()) <= NAME_WORDS and not any(
        c.isdigit() or c in f"$:{UNREADABLE}" for c in value
    )
    return value if plain and not _ABOUT_A_PERSON.search(value) else None


def _proper(text: str) -> bool:
    """A name has at least two capitalised words; "Medical supplies" has one."""
    return sum(word[0].isupper() for word in text.split()) >= 2


def _organisation(
    rows: Rows,
    above: Rows,
    labels: re.Pattern[str],
    words: re.Pattern[str],
    unlike: re.Pattern[str] | None = None,
) -> str | None:
    """After its label on the same cell, or else the only one above the charges.

    When the label is printed, nothing else is taken instead of its value.
    """
    values = [(value, inline) for _, value, inline in labelled(rows, labels)]
    if any(labels.search(cell.text) for row in rows for cell in row):
        return _one(value for value, inline in values if inline and _name(value))
    return _one(
        cell.text
        for row in above
        for cell in row
        if _name(cell.text)
        and words.search(cell.text)
        and not _TITLE_WORDS.search(cell.text)
        and not (unlike and unlike.search(cell.text))
        and _proper(cell.text)
    )


def read_header(rows: Rows, above: Rows, *, month_first: bool) -> tuple[Header, list[str]]:
    """The header, and every account and claim number seen, to keep out of the text.

    `above` holds the lines over the first charge, where a name may stand unlabelled.
    """
    account, accounts = _read(_theirs(rows, _ACCOUNT), _ACCOUNT, _identifier)
    claim, claims = _read(_theirs(rows, _CLAIM), _CLAIM, _identifier)
    statement, _ = _read(
        rows, _STATEMENT_DATE, lambda value: _one(dates(value, month_first=month_first))
    )
    header = Header(
        provider=_organisation(rows, above, _PROVIDER, _PROVIDER_WORDS, _NOT_PROVIDER),
        plan=_organisation(rows, above, _PLAN, _PLAN_WORDS),
        account=account,
        claim=claim,
        statement_date=statement,
    )
    return header, accounts + claims
