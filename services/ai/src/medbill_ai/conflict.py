"""Find two codes billed for one day when one already includes the other."""

from datetime import date

from medbill_contracts.models import (
    BillLine,
    CheckName,
    CheckRun,
    Confidence,
    Finding,
    UnclearField,
)

from medbill_ai.codeset import Rule
from medbill_ai.lines import (
    check_run,
    count,
    credit_reasons,
    may_be_credited,
    modifiers,
    money,
    reversals,
    rows_missing,
    skipped_reasons,
    unread_values,
)

EXCUSING_MODIFIERS = frozenset({"M1", "M2"})


def _finding(rule: Rule, day: date, main: list[BillLine], included: list[BillLine]) -> Finding:
    lines = main + included
    cents = sum(line.chargeCents or 0 for line in included)
    ids = [line.id for line in lines]
    return Finding(
        id=f"{CheckName.code_conflict}:{'+'.join(ids)}",
        check=CheckName.code_conflict,
        confidence=Confidence.medium,
        title="Possible charge for something already included",
        explanation=(
            f"Codes {rule.code} and {rule.includes} are both billed on {day}. {rule.reason} "
            f"So the {money(cents)} for code {rule.includes} may be an error."
        ),
        lineIds=ids,
        amountCents=cents,
        evidence=[line.evidence for line in lines],
    )


def check_conflicts(
    lines: list[BillLine], rules: list[Rule], unclear: list[UnclearField]
) -> tuple[CheckRun, list[Finding]]:
    unread = unread_values([line.id for line in lines], unclear)
    credits = reversals(lines, unread)
    billed: list[tuple[date, str, BillLine]] = []
    judged = unreadable = missing = 0
    for line in lines:
        bad = unread.get(line.id, set())
        day = None if "serviceDate" in bad else line.serviceDate
        code = None if "code" in bad else line.code
        cents = None if "chargeCents" in bad else line.chargeCents
        if line.id in credits.unmatchable:
            continue
        # Only what is still charged for can be charged twice over.
        if line.id in credits.taken_back or (cents is not None and cents <= 0):
            judged += 1
        elif day is None or code is None or cents is None:
            if bad & {"serviceDate", "code", "chargeCents"}:
                unreadable += 1
            else:
                missing += 1
        else:
            judged += 1
            billed.append((day, code, line))

    findings: list[Finding] = []
    questioned: set[str] = set()  # So that no charge is counted in two findings.
    unsure: set[str] = set()
    held: set[str] = set()
    for rule in rules:
        for day in sorted({day for day, _, _ in billed if rule.in_force(day)}):
            sides = [
                [line for on, code, line in billed if on == day and code == wanted]
                for wanted in (rule.code, rule.includes)
            ]
            if rule.modifierAllowed:
                sides = [
                    [line for line in side if not modifiers(line) & EXCUSING_MODIFIERS]
                    for side in sides
                ]
                # An unread modifier might be the one that allows both codes.
                unknown = {
                    line.id
                    for side in sides
                    for line in side
                    if "modifiers" in unread.get(line.id, set())
                }
                if all(sides):
                    unsure |= unknown
                sides = [[line for line in side if line.id not in unknown] for side in sides]
            main, included = sides
            included = [line for line in included if line.id not in questioned]
            if main:
                credited = {
                    line.id for line in included if may_be_credited(line, credits.unapplied, unread)
                }
                held |= credited
                included = [line for line in included if line.id not in credited]
            if main and included:
                questioned.update(line.id for line in included)
                findings.append(_finding(rule, day, main, included))

    reasons = skipped_reasons(unreadable, missing, "date, code or amount")
    reasons += credit_reasons(credits.unmatchable)
    if held:
        reasons.append(
            f"Did not flag {count(len(held), 'charge')} that a credit on the bill may belong to"
        )
    if unsure:
        reasons.append(f"Could not read the modifiers of {count(len(unsure), 'line')}")
    if rows_missing(unclear):
        reasons.append("Some lines of the bill could not be read")
    if not judged:
        reasons = reasons or ["The bill has no line items to compare"]
    return check_run(CheckName.code_conflict, reasons, ran=judged > 0), findings
