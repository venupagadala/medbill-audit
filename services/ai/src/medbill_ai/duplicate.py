"""Find the same charge billed more than once. No model is involved.

Two lines match when they have the same code, service date, time (or neither has
one), set of modifiers, units and amount. Lines without a code are matched on
description instead. Confidence drops when a time or code is absent, or when a
compared value could not be read. A negative line with the same details reverses
one charge.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date

from medbill_contracts.models import (
    BillLine,
    CheckName,
    CheckRun,
    Confidence,
    Finding,
    Status2,
    UnclearField,
)

_UNCLEAR_LINE = re.compile(
    r"/bill/lines/(\d+)/(?:serviceDate|serviceTime|code|modifiers|units|chargeCents)"
)


@dataclass(frozen=True)
class _Key:
    code: str | None
    description: str | None  # Compared only when there is no code.
    day: date
    time: str | None
    units: int
    cents: int  # Without its sign, so that a reversal matches its charge.
    modifiers: frozenset[str]


def _words(description: str | None) -> str | None:
    return " ".join(description.split()).casefold() if description else None


def _key(line: BillLine) -> _Key | None:
    """None when the line lacks a value without which it cannot be compared."""
    description = None if line.code else _words(line.description)
    if line.serviceDate is None or line.units is None or line.chargeCents is None:
        return None
    if not (line.code or description):
        return None
    modifiers = frozenset(m.upper() for m in line.modifiers or [])
    return _Key(
        line.code,
        description,
        line.serviceDate,
        line.serviceTime,
        line.units,
        abs(line.chargeCents),
        modifiers,
    )


def _finding(key: _Key, lines: list[BillLine], excess: int, *, unread: bool) -> Finding:
    if key.code:
        confidence = Confidence.high if key.time else Confidence.medium
    else:
        confidence = Confidence.medium if key.time else Confidence.low
    if unread and confidence == Confidence.high:
        confidence = Confidence.medium
    service = f"code {key.code}" if key.code else "the same description"
    when = f"{key.day} at {key.time}" if key.time else f"{key.day}"
    caveat = "" if key.time else " No service time is shown, so these may be separate services."
    if unread:
        caveat += " Some values on these lines could not be read."
    ids = [line.id for line in lines]
    return Finding(
        id=f"{CheckName.duplicate_charge}:{'+'.join(ids)}",
        check=CheckName.duplicate_charge,
        confidence=confidence,
        title="Possible duplicate charge",
        explanation=(
            f"{len(lines)} lines bill {service} on {when} with the same units, amount and "
            f"modifiers.{caveat}"
        ),
        lineIds=ids,
        amountCents=key.cents * excess,
        evidence=[line.evidence for line in lines],
    )


def _one_lacks_a_value(keys: list[_Key]) -> bool:
    """Whether lines differ only because a time or code is absent from some of them."""
    times: defaultdict[_Key, set[str | None]] = defaultdict(set)
    codes: defaultdict[_Key, set[str | None]] = defaultdict(set)
    for key in keys:
        times[replace(key, time=None)].add(key.time)
        codes[replace(key, code=None, description=None)].add(key.code)
    return any(None in seen and len(seen) > 1 for seen in [*times.values(), *codes.values()])


def check_duplicates(
    lines: list[BillLine],
    unclear: list[UnclearField] | None = None,
    *,
    rows_omitted: bool = False,
) -> tuple[CheckRun, list[Finding]]:
    """`unclear` and `rows_omitted` are what extraction could not read."""
    unread_ids = {
        lines[int(match[1])].id
        for field in unclear or []
        if (match := _UNCLEAR_LINE.fullmatch(field.path)) and int(match[1]) < len(lines)
    }
    keyed = [(key, line) for line in lines if (key := _key(line))]
    if not keyed:
        run = CheckRun(
            check=CheckName.duplicate_charge,
            status=Status2.not_run,
            reason="No line items could be compared",
        )
        return run, []

    groups: defaultdict[_Key, list[BillLine]] = defaultdict(list)
    reversals: defaultdict[_Key, int] = defaultdict(int)
    for key, line in keyed:
        cents = line.chargeCents or 0
        if cents > 0:
            groups[key].append(line)
        elif cents < 0:
            reversals[replace(key, time=None)] += 1

    findings = []
    for key, group in groups.items():
        untimed = replace(key, time=None)
        excess = len(group) - 1
        used = min(reversals[untimed], excess)
        reversals[untimed] -= used
        if excess > used:
            unread = any(line.id in unread_ids for line in group)
            findings.append(_finding(key, group, excess - used, unread=unread))

    reasons = []
    if rows_omitted or unread_ids or len(keyed) < len(lines):
        reasons.append("Some lines or values of the bill could not be read")
    if _one_lacks_a_value([key for key, _ in keyed]):
        reasons.append("Some similar lines could not be compared: a time or code is missing")
    run = CheckRun(
        check=CheckName.duplicate_charge,
        status=Status2.partial if reasons else Status2.completed,
        reason=". ".join(reasons) or None,
    )
    return run, findings
