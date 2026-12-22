"""Check that a value the model returned is really in the text it cited.

Each function returns the parsed value, or None when the value is malformed or
not in the cited text.
"""

import re
from datetime import date

from medbill_ai.values import MONEY, cents_of, clock, dates, times, tokens


def money(value: str, cited: str, *, signed: bool = True) -> int | None:
    """The sign must match the printed one, unless the caller only wants the size."""
    wanted = MONEY.fullmatch(value.strip())
    if not wanted or (cents := cents_of(wanted)) is None:
        return None
    for found in MONEY.finditer(cited):
        other = cents_of(found)
        # A bare number such as a unit count is not an amount.
        if other is None or not any(mark in found[0] for mark in "$.,"):
            continue
        if other == cents or (not signed and abs(other) == abs(cents)):
            return cents if signed else abs(cents)
    return None


def day(value: str, cited: str, *, month_first: bool = True) -> date | None:
    # The model may rewrite a date, so its own value is read the usual way.
    wanted = list(dates(value.strip()))
    if len(wanted) == 1 and wanted[0] in dates(cited, month_first=month_first):
        return wanted[0]
    return None


def time(value: str, cited: str) -> str | None:
    wanted = clock(value)
    return wanted if wanted and wanted in times(cited) else None


def phrase(value: str, cited: str) -> str | None:
    """A run of whole words, ignoring case and spacing."""
    wanted = " ".join(value.split())
    haystack = " ".join(cited.split())
    if wanted and re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", haystack, re.IGNORECASE):
        return wanted
    return None


def token(value: str, cited: str) -> str | None:
    """One whole word, such as a code or a modifier."""
    wanted = value.strip()
    return wanted if wanted and wanted in tokens(cited) else None


def count(value: str, cited: str) -> int | None:
    found = token(value, cited)
    if found and found.isascii() and found.isdigit() and 0 < int(found) < 100_000:
        return int(found)
    return None
