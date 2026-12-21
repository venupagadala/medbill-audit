"""Check that a value the model returned is really in the text it cited.

Each function returns the parsed value, or None when the value is malformed or
not in the cited text.
"""

import re
from datetime import date, datetime

_MONEY = re.compile(
    r"(?<![\w.,$-])(?P<open>\()?(?P<sign>-)?\$?[ ]?(?P<minus>-)?"
    r"(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d\d)?|\d+(?:\.\d\d)?)(?![\w/:]|[.,-]\d)\)?"
)
DATE = re.compile(
    r"\b(?:\d{4}-\d\d-\d\d|\d{1,2}/\d{1,2}/(?:\d{4}|\d\d)|[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4})\b"
)
_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%b %d, %Y", "%B %d, %Y")
_TIME = re.compile(r"(?<![\d:])\d{1,2}:\d\d(?:[ ]?[AaPp]\.?[Mm]\.?)?(?![\d:])")
MAX_CENTS = 10**12


def _cents(match: re.Match[str]) -> int | None:
    whole, _, fraction = match["number"].replace(",", "").partition(".")
    cents = int(whole) * 100 + int(fraction or 0)
    negative = match["sign"] or match["minus"] or (match["open"] and match[0].endswith(")"))
    if cents > MAX_CENTS:
        return None
    return -cents if negative else cents


def money(value: str, cited: str) -> int | None:
    wanted = _MONEY.fullmatch(value.strip())
    if not wanted or (cents := _cents(wanted)) is None:
        return None
    for found in _MONEY.finditer(cited):
        # A bare number such as a unit count is not an amount.
        if any(mark in found[0] for mark in "$.,") and _cents(found) == cents:
            return cents
    return None


def _as_date(value: str) -> date | None:
    for form in _DATE_FORMATS:
        try:
            return datetime.strptime(value.replace(".", ""), form).date()  # noqa: DTZ007
        except ValueError:
            continue
    return None


def day(value: str, cited: str) -> date | None:
    wanted = _as_date(value.strip())
    if wanted and any(_as_date(found) == wanted for found in DATE.findall(cited)):
        return wanted
    return None


def _as_time(value: str) -> str | None:
    text = value.replace(".", "").replace(" ", "").upper()
    for form in ("%H:%M", "%I:%M%p"):
        try:
            return datetime.strptime(text, form).strftime("%H:%M")  # noqa: DTZ007
        except ValueError:
            continue
    return None


def time(value: str, cited: str) -> str | None:
    wanted = _as_time(value)
    if wanted and any(_as_time(found) == wanted for found in _TIME.findall(cited)):
        return wanted
    return None


def phrase(value: str, cited: str) -> str | None:
    """A run of whole words, ignoring case and spacing."""
    wanted = " ".join(value.split())
    haystack = " ".join(cited.split())
    if wanted and re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", haystack, re.IGNORECASE):
        return wanted
    return None


def token(value: str, cited: str) -> str | None:
    """One whole space-separated word, such as a code or a modifier."""
    wanted = value.strip()
    return wanted if wanted and wanted in [w.strip(",;") for w in cited.split()] else None


def count(value: str, cited: str) -> int | None:
    found = token(value, cited)
    if found and found.isascii() and found.isdigit() and 0 < int(found) < 100_000:
        return int(found)
    return None
