"""Read dates, times, amounts and codes as US bills print them."""

import re
from collections.abc import Iterator
from datetime import date

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
)
DATE = re.compile(
    r"(?<![\w/.-])(?:"
    r"(?P<y1>\d{4})(?P<s1>[-/.])(?P<m1>\d\d?)(?P=s1)(?P<d1>\d\d?)"
    r"|(?P<a>\d\d?)(?P<s2>[-/.])(?P<b>\d\d?)(?P=s2)(?P<y2>\d{4}|\d\d)"
    rf"|(?P<m3>{_MONTH})[ -]?(?P<d3>\d\d?)(?:st|nd|rd|th)?(?:, ?| |-)(?P<y3>\d{{4}})"
    rf"|(?P<d4>\d\d?)[ /-](?P<m4>{_MONTH})[ /,-] ?(?P<y4>\d{{4}}|\d\d)"
    r")(?![\w/-]|\.\d)",
    re.IGNORECASE,
)


def _date_of(found: re.Match[str], month_first: bool) -> date | None:
    """None when the text is no real date, or day and month cannot be told apart."""
    try:
        if found["y1"]:
            return date(int(found["y1"]), int(found["m1"]), int(found["d1"]))
        if found["a"]:
            first, second = int(found["a"]), int(found["b"])
            if first > 12:
                month, day = second, first
            elif second > 12 or first == second:
                month, day = first, second
            # Slashes and dashes mean month first on a US bill. Dots often do not.
            elif found["s2"] == "." or not month_first:
                return None
            else:
                month, day = first, second
            year = found["y2"]
        else:
            name = found["m3"] or found["m4"]
            month = _MONTHS.index(name[:3].lower()) + 1
            day = int(found["d3"] or found["d4"])
            year = found["y3"] or found["y4"]
        return date(int(year) + (2000 if len(year) == 2 else 0), month, day)
    except ValueError:
        return None


def dates(text: str, *, month_first: bool = True) -> Iterator[date]:
    for found in DATE.finditer(text):
        if parsed := _date_of(found, month_first):
            yield parsed


def is_day_first(text: str) -> bool:
    """Whether the text holds a numeric date that can only be read day first."""
    return any(found["a"] and int(found["a"]) > 12 for found in DATE.finditer(text))


MONEY = re.compile(
    r"(?<![\w.,$/:-])(?P<open>\()?(?P<lead>-[ ]?|less[ ])?(?:USD[ ]?|\$[ ]?)?(?P<minus>-)?"
    r"(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d\d)?|\d+(?:\.\d\d)?)(?:[ ]?USD\b)?(?P<close>\))?"
    r"(?P<trail>-(?![\w$])|[ ]-(?![ ]?[\w$])|[ ]?CR\b)?(?![\w/:]|[.,-]\d)",
    re.IGNORECASE,
)
_MARKED = re.compile(r"\$|USD|\.\d\d", re.IGNORECASE)
MAX_CENTS = 10**12


def cents_of(found: re.Match[str]) -> int | None:
    whole, _, fraction = found["number"].replace(",", "").partition(".")
    cents = int(whole) * 100 + int(fraction or 0)
    if cents > MAX_CENTS:
        return None
    negative = (
        found["lead"] or found["minus"] or found["trail"] or (found["open"] and found["close"])
    )
    return -cents if negative else cents


def amounts(text: str) -> list[re.Match[str]]:
    """Amounts of money, leaving out bare numbers such as unit counts and years."""
    return [found for found in MONEY.finditer(DATE.sub(" ; ", text)) if _MARKED.search(found[0])]


_CLOCK = re.compile(r"(?<![\d:])(\d{1,2}):(\d\d)(?:[ ]?([ap])\.?m\b\.?)?(?![\d:])", re.IGNORECASE)
_DIGITS = re.compile(r"(?<![\w.,:$/-])([01]\d|2[0-3])([0-5]\d)(?![\w.,:/-])")


def _clock_of(found: re.Match[str]) -> str | None:
    hour, minute = int(found[1]), int(found[2])
    half = (found.re is _CLOCK and found[3] or "").lower()
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "p" else 0)
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


def clock(value: str) -> str | None:
    """`HH:MM` for a value that is one time and nothing else."""
    text = value.strip()
    found = _CLOCK.fullmatch(text) or _DIGITS.fullmatch(text)
    return _clock_of(found) if found else None


def times(text: str) -> list[str]:
    """Every time printed in the text, including four digits such as 0605."""
    rest = DATE.sub(" ; ", text)
    found = [*_CLOCK.finditer(rest), *_DIGITS.finditer(rest)]
    return [parsed for match in found if (parsed := _clock_of(match))]


# The shapes of a billing code and of a modifier, never a list of real ones.
CODE = re.compile(r"[A-Z]{2,6}-\d{2,5}|[A-Z]\d{4}|\d{5}")
MODIFIER = re.compile(r"(?!AM|PM|CR)(?:[A-Z]{2}|[A-Z]\d|\d[A-Z])")
_JOINED = re.compile(r"(.+?)[-/]([A-Z]{2}|[A-Z]\d|\d[A-Z])")


def tokens(text: str) -> list[str]:
    """Space-separated words, with a code and its modifier taken apart."""
    result = []
    for word in text.split():
        word = word.strip(",;:")
        joined = _JOINED.fullmatch(word)
        if joined and CODE.fullmatch(joined[1]):
            result += [joined[1], joined[2]]
        elif word:
            result.append(word)
    return result
