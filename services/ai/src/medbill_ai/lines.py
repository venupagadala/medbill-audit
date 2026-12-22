"""What the checks share: unread values, matching and reversed charges, and results."""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from medbill_contracts.models import BillLine, CheckName, CheckRun, Status2, UnclearField

_UNREAD_LINE = re.compile(r"/(bill|eob)/lines/(\d+)/(\w+)")


def unread_values(
    ids: Sequence[str], unclear: Sequence[UnclearField], document: str = "bill"
) -> dict[str, set[str]]:
    """The names of the values of each line that extraction could not read, by line id."""
    unread: defaultdict[str, set[str]] = defaultdict(set)
    for field in unclear:
        match = _UNREAD_LINE.fullmatch(field.path)
        if match and match[1] == document and int(match[2]) < len(ids):
            unread[ids[int(match[2])]].add(match[3])
    return dict(unread)


def rows_missing(unclear: Sequence[UnclearField], document: str = "bill") -> bool:
    # A charge total that the lines do not add up to means a line may be missing.
    return any(
        field.path.startswith(f"/{document}/lines/-")
        or (field.path == f"/{document}/totals/chargesCents" and bool(field.value))
        for field in unclear
    )


def words(description: str | None) -> str | None:
    return " ".join(description.split()).casefold() if description else None


def modifiers(line: BillLine) -> frozenset[str]:
    return frozenset(m.upper() for m in line.modifiers or [])


@dataclass(frozen=True)
class Key:
    code: str | None
    description: str | None  # Compared only when there is no code.
    day: date
    time: str | None
    units: int
    cents: int  # Without its sign, so that a reversal matches its charge.
    modifiers: frozenset[str]


def key(line: BillLine) -> Key | None:
    """None when the line lacks a value without which it cannot be compared."""
    description = None if line.code else words(line.description)
    if line.serviceDate is None or line.units is None or line.chargeCents is None:
        return None
    if not (line.code or description):
        return None
    return Key(
        line.code,
        description,
        line.serviceDate,
        line.serviceTime,
        line.units,
        abs(line.chargeCents),
        modifiers(line),
    )


_REVERSAL_VALUES = {"serviceDate", "code", "modifiers", "units", "chargeCents"}


@dataclass(frozen=True)
class Reversals:
    taken_back: set[str]  # Charges that a credit reverses exactly, one for each.
    unapplied: dict[str, BillLine]  # Credits that reverse no charge exactly, by line id.


def reversals(lines: Sequence[BillLine], unread: dict[str, set[str]]) -> Reversals:
    """Match each negative line to a charge with the same details, whatever the time."""
    charges: defaultdict[Key, list[str]] = defaultdict(list)
    credits = []
    for line in lines:
        bad = unread.get(line.id, set())
        # A description is compared only when there is no code.
        compared = _REVERSAL_VALUES if line.code else _REVERSAL_VALUES | {"description"}
        found = None if bad & compared else key(line)
        match = replace(found, time=None) if found else None
        cents = None if "chargeCents" in bad else line.chargeCents
        if cents is not None and cents < 0:
            credits.append((line, match))
        elif cents and match:
            charges[match].append(line.id)

    result = Reversals(set(), {})
    for credit, match in credits:
        if match and charges[match]:
            result.taken_back.add(charges[match].pop())
        else:
            result.unapplied[credit.id] = credit
    return result


def creditable_cents(charge: BillLine, credits: Reversals, unread: dict[str, set[str]]) -> int:
    """How much the unapplied credits that may belong to the charge add up to.

    A credit may belong to a charge when nothing known about the two says otherwise.
    """

    def known(line: BillLine, name: str) -> object:
        value = None if name in unread.get(line.id, set()) else getattr(line, name)
        return words(value) if name == "description" else value

    def differ(credit: BillLine, name: str) -> bool:
        first, second = known(charge, name), known(credit, name)
        return first is not None and second is not None and first != second

    total = 0
    for credit in credits.unapplied.values():
        # Where no code is printed, as on a discount, the description says what it is for,
        # unless the amount is exactly the charge: it may then be a reversal worded otherwise.
        uncoded = credit.code is None and "code" not in unread.get(credit.id, set())
        described = uncoded and -(credit.chargeCents or 0) != charge.chargeCents
        names = ["code", "serviceDate", *(["description"] if described else [])]
        if not any(differ(credit, name) for name in names):
            total -= credit.chargeCents or 0
    return total


def skipped_reasons(unread: int, missing: int, values: str) -> list[str]:
    """Why lines could not be checked, telling unread values from absent ones."""
    reasons = []
    if unread:
        reasons.append(f"Could not read the {values} of {count(unread, 'line')}")
    if missing:
        reasons.append(f"The {values} is missing on {count(missing, 'line')}")
    return reasons


def credit_reasons(credits: Reversals) -> list[str]:
    if not credits.unapplied:
        return []
    return [f"Could not match {count(len(credits.unapplied), 'credit')} on the bill to a charge"]


def money(cents: int) -> str:
    sign, cents = ("-" if cents < 0 else ""), abs(cents)
    return f"{sign}${cents // 100:,}.{cents % 100:02d}"


def check_run(check: CheckName, reasons: list[str], *, ran: bool = True) -> CheckRun:
    """Completed without reasons, partial with them, and not_run when nothing was judged."""
    status = Status2.partial if reasons else Status2.completed
    return CheckRun(
        check=check,
        status=status if ran else Status2.not_run,
        reason=". ".join(reasons) or None,
    )


def count(number: int, what: str) -> str:
    return f"{number} {what}" if number == 1 else f"{number} {what}s"
