"""Find lines charged at far more than their reference price."""

from medbill_contracts.models import (
    BillLine,
    CheckName,
    CheckRun,
    Confidence,
    Finding,
    UnclearField,
)

from medbill_ai.lines import check_run, count, money, reversed_ids, rows_missing, unread_values

TIMES_REFERENCE = 3


def _finding(line: BillLine, cents: int, units: int, reference: int) -> Finding:
    return Finding(
        id=f"{CheckName.high_price}:{line.id}",
        check=CheckName.high_price,
        confidence=Confidence.low,
        title="Possible high price",
        explanation=(
            f"Code {line.code} is charged {money(cents)} for {count(units, 'unit')}. That is "
            f"more than {TIMES_REFERENCE} times the reference price of "
            f"{money(reference * units)}. A high price is not proof of an error, but you can "
            "ask the hospital to explain it."
        ),
        lineIds=[line.id],
        evidence=[line.evidence],
    )


def check_prices(
    lines: list[BillLine], prices: dict[str, int], unclear: list[UnclearField]
) -> tuple[CheckRun, list[Finding]]:
    unread = unread_values([line.id for line in lines], unclear)
    taken_back = reversed_ids(lines, unread)
    findings: list[Finding] = []
    judged = unpriced = unreadable = 0
    for line in lines:
        bad = unread.get(line.id, set())
        cents = None if "chargeCents" in bad else line.chargeCents
        units = None if "units" in bad else line.units
        code = None if "code" in bad else line.code
        # A credit, a free line or a charge that was taken back cannot be too high.
        if line.id in taken_back or (cents is not None and cents <= 0):
            judged += 1
        elif cents is None or "code" in bad:
            unreadable += 1
        elif code is None or code not in prices:
            unpriced += 1
        elif units is None:
            unreadable += 1
        else:
            judged += 1
            if cents > TIMES_REFERENCE * prices[code] * units:
                findings.append(_finding(line, cents, units, prices[code]))

    reasons = []
    if unpriced:
        reasons.append(f"Skipped {count(unpriced, 'line')} with no reference price")
    if unreadable:
        reasons.append(f"Could not read enough of {count(unreadable, 'line')}")
    if rows_missing(unclear):
        reasons.append("Some lines of the bill could not be read")
    if not judged:
        reasons = reasons or ["The bill has no line items to compare"]
    return check_run(CheckName.high_price, reasons, ran=judged > 0), findings
