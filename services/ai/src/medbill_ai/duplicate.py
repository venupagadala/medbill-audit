"""Find the same charge billed more than once. No model is involved.

Two lines match when they have the same code, service date, units, amount and set
of modifiers. Lines without a code are matched on description instead. Matching
lines at different times are separate services. When a time is missing the lines
may still be separate, so the confidence is lower. A negative line with the same
details reverses one charge.
"""

from collections import defaultdict
from datetime import date

from medbill_contracts.models import BillLine, CheckName, CheckRun, Confidence, Finding, Status2

_Key = tuple[str | None, str, date, int, int, frozenset[str]]


def _key(line: BillLine) -> _Key:
    description = "" if line.code else " ".join(line.description.split()).casefold()
    modifiers = frozenset(m.upper() for m in line.modifiers or [])
    return (line.code, description, line.serviceDate, line.units, abs(line.chargeCents), modifiers)


def _finding(lines: list[BillLine], excess: int) -> Finding:
    first = lines[0]
    timed = all(line.serviceTime for line in lines)
    if first.code:
        confidence = Confidence.high if timed else Confidence.medium
    else:
        confidence = Confidence.medium if timed else Confidence.low
    service = f"code {first.code}" if first.code else "the same description"
    when = f"{first.serviceDate}" + (f" at {first.serviceTime}" if timed else "")
    caveat = "" if timed else " A service time is missing, so these may be separate services."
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
        amountCents=first.chargeCents * excess,
        evidence=[line.evidence for line in lines],
    )


def check_duplicates(
    lines: list[BillLine], *, incomplete: bool = False
) -> tuple[CheckRun, list[Finding]]:
    """`incomplete` says that some rows of the bill could not be read."""
    if not lines:
        run = CheckRun(
            check=CheckName.duplicate_charge,
            status=Status2.not_run,
            reason="No line items could be read",
        )
        return run, []

    groups: defaultdict[_Key, list[BillLine]] = defaultdict(list)
    reversals: defaultdict[_Key, int] = defaultdict(int)
    for line in lines:
        if line.chargeCents > 0:
            groups[_key(line)].append(line)
        elif line.chargeCents < 0:
            reversals[_key(line)] += 1

    findings = []
    for key, group in groups.items():
        times = {line.serviceTime for line in group}
        if None in times:
            candidates = [(group, len(group) - max(len(times - {None}), 1))]
        else:
            same = [[x for x in group if x.serviceTime == t] for t in sorted(filter(None, times))]
            candidates = [(at_once, len(at_once) - 1) for at_once in same]
        for matched, excess in candidates:
            used = min(reversals[key], excess)
            reversals[key] -= used
            if excess - used > 0:
                findings.append(_finding(matched, excess - used))

    run = CheckRun(
        check=CheckName.duplicate_charge,
        status=Status2.partial if incomplete else Status2.completed,
        reason="Some rows of the bill could not be read" if incomplete else None,
    )
    return run, findings
