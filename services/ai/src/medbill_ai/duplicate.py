"""Find the same charge billed more than once. No model is involved.

Two lines match when they have the same code, service date, time (or neither has
one), set of modifiers, units and amount. Lines without a code are matched on
description instead. Confidence drops when a time or code is absent. A line with a
compared value that could not be read matches nothing, because what was not read
cannot be called equal. A negative line with the same details reverses one charge,
and a finding is less sure when a credit that reverses none may belong to it.
"""

from collections import defaultdict
from dataclasses import replace

from medbill_contracts.models import (
    BillLine,
    CheckName,
    CheckRun,
    Confidence,
    Finding,
    UnclearField,
)

from medbill_ai.lines import (
    Key,
    Reversals,
    check_run,
    credit_reasons,
    creditable_cents,
    key,
    reversals,
    rows_missing,
    unread_values,
)

_COMPARED = {"serviceDate", "serviceTime", "code", "modifiers", "units", "chargeCents"}


def _finding(match: Key, lines: list[BillLine], excess: int) -> Finding:
    if match.code:
        confidence = Confidence.high if match.time else Confidence.medium
    else:
        confidence = Confidence.medium if match.time else Confidence.low
    service = f"code {match.code}" if match.code else "the same description"
    when = f"{match.day} at {match.time}" if match.time else f"{match.day}"
    caveat = "" if match.time else " No service time is shown, so these may be separate services."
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
        amountCents=match.cents * excess,
        evidence=[line.evidence for line in lines],
    )


def _one_lacks_a_value(keys: list[Key]) -> bool:
    """Whether lines differ only because a time or code is absent from some of them."""
    times: defaultdict[Key, set[str | None]] = defaultdict(set)
    codes: defaultdict[Key, set[str | None]] = defaultdict(set)
    for match in keys:
        times[replace(match, time=None)].add(match.time)
        codes[replace(match, code=None, description=None)].add(match.code)
    return any(None in seen and len(seen) > 1 for seen in [*times.values(), *codes.values()])


def check_duplicates(
    lines: list[BillLine], unclear: list[UnclearField] | None = None
) -> tuple[CheckRun, list[Finding]]:
    """`unclear` is what extraction could not read."""
    values = unread_values([line.id for line in lines], unclear or [])
    unread = {line_id for line_id, names in values.items() if names & _COMPARED}
    omitted = rows_missing(unclear or [])
    keyed = [(found, line) for line in lines if line.id not in unread and (found := key(line))]
    if not keyed:
        reason = "No line items could be compared"
        return check_run(CheckName.duplicate_charge, [reason], ran=False), []

    groups: defaultdict[Key, list[BillLine]] = defaultdict(list)
    reversed_charges: defaultdict[Key, int] = defaultdict(int)
    for match, line in keyed:
        cents = line.chargeCents or 0
        if cents > 0:
            groups[match].append(line)
        elif cents < 0:
            reversed_charges[replace(match, time=None)] += 1

    credits = reversals(lines, values)
    # Also those with a value this check compares and could not read, such as the time.
    doubtful = Reversals(
        set(),
        credits.unapplied
        | {line.id: line for line in lines if line.id in unread and (line.chargeCents or 0) < 0},
    )
    findings = []
    for match, group in groups.items():
        untimed = replace(match, time=None)
        excess = len(group) - 1
        used = min(reversed_charges[untimed], excess)
        reversed_charges[untimed] -= used
        if excess > used:
            finding = _finding(match, group, excess - used)
            if any(creditable_cents(line, doubtful, values) for line in group):
                finding.confidence = Confidence.low
                finding.explanation += " A credit that could not be matched may cancel one of them."
            findings.append(finding)

    reasons = []
    if omitted or len(keyed) < len(lines):
        reasons.append("Some lines or values of the bill could not be read")
    if _one_lacks_a_value([match for match, _ in keyed]):
        reasons.append("Some similar lines could not be compared: a time or code is missing")
    reasons += credit_reasons(credits)
    return check_run(CheckName.duplicate_charge, reasons), findings
