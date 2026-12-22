"""Compare what the bill asks the patient to pay with what the insurer says they owe.

Insurance statements often leave out codes, so lines are matched on date and amount, and
on description to say how sure the match is. The bill asking for less is not a problem.
"""

import re
from collections import Counter
from datetime import date

from medbill_contracts.models import (
    Bill,
    CheckName,
    CheckRun,
    Confidence,
    Eob,
    Finding,
    UnclearField,
)

from medbill_ai.lines import (
    check_run,
    money,
    reversals,
    rows_missing,
    unread_values,
    words,
)

Service = tuple[date, int, str | None]  # Date, amount billed and description.


def _name(provider: str | None) -> list[str]:
    return re.findall(r"\w+", (provider or "").casefold())


def _bill_services(bill: Bill, unclear: list[UnclearField]) -> tuple[list[Service], bool]:
    """The charges still standing, and whether every line could be read."""
    unread = unread_values([line.id for line in bill.lines], unclear)
    taken_back = reversals(bill.lines, unread).taken_back
    services, whole = [], not rows_missing(unclear)
    for line in bill.lines:
        bad = unread.get(line.id, set())
        unreadable = bad & {"serviceDate", "chargeCents"}
        if unreadable or line.serviceDate is None or line.chargeCents is None:
            whole = False
        elif line.chargeCents > 0 and line.id not in taken_back:
            services.append((line.serviceDate, line.chargeCents, words(line.description)))
    return services, whole


def _eob_services(eob: Eob, unclear: list[UnclearField]) -> tuple[list[Service], bool]:
    unread = unread_values([line.id for line in eob.lines], unclear, "eob")
    services, whole = [], not rows_missing(unclear, "eob")
    reversals: Counter[tuple[date, int]] = Counter()
    for line in eob.lines:
        bad = unread.get(line.id, set()) & {"serviceDate", "billedCents"}
        if bad or line.serviceDate is None or line.billedCents is None:
            whole = False
        elif line.billedCents > 0:
            services.append((line.serviceDate, line.billedCents, words(line.description)))
        elif line.billedCents < 0:
            reversals[line.serviceDate, -line.billedCents] += 1
    standing = []
    for service in services:
        if reversals[service[:2]]:
            reversals[service[:2]] -= 1
        else:
            standing.append(service)
    return standing, whole


def _shared(first: list[Service], second: list[Service], parts: int) -> int:
    """How many services pair off one to one on their first `parts` values."""
    return (Counter(s[:parts] for s in first) & Counter(s[:parts] for s in second)).total()


def check_eob(
    bill: Bill, eob: Eob | None, unclear: list[UnclearField]
) -> tuple[CheckRun, list[Finding]]:
    def not_run(reason: str) -> tuple[CheckRun, list[Finding]]:
        return check_run(CheckName.eob_mismatch, [reason], ran=False), []

    paths = {field.path for field in unclear}
    if eob is None:
        tried = any(path == "/eob" or path.startswith("/eob/") for path in paths)
        return not_run(f"The insurance statement {'could not be read' if tried else 'is missing'}")

    charged, bill_whole = _bill_services(bill, unclear)
    covered, eob_whole = _eob_services(eob, unclear)
    whole = bill_whole and eob_whole
    paired = _shared(charged, covered, 2)
    same = whole and 0 < paired == len(charged) == len(covered)
    names = _name(bill.provider), _name(eob.provider)
    other_provider = all(names) and names[0] != names[1]
    if other_provider and not same:
        return not_run("The insurance statement names a different provider")
    if whole and charged and covered and not paired:
        return not_run("The insurance statement seems to be for other services")

    due = None if "/bill/totals/patientDueCents" in paths else bill.totals.patientDueCents
    owes = None if "/eob/patientOwesCents" in paths else eob.patientOwesCents
    if due is None:
        return not_run("The amount the bill asks you to pay could not be read")
    if owes is None:
        return not_run("The amount you owe on the insurance statement could not be read")

    reasons = []
    caveat = ""
    if not same:
        confidence = Confidence.low
        reasons.append("Could not match every charge on the bill to the insurance statement")
        caveat = (
            " The two may not cover the same services, so check that before you dispute anything."
        )
    elif other_provider or _shared(charged, covered, 3) < paired:
        confidence = Confidence.medium
    else:
        confidence = Confidence.high

    findings: list[Finding] = []
    # The bill may ask for nothing, or hold a credit: then there is nothing to overpay.
    if due > 0 and due > owes:
        printed = (bill.totals.patientDueEvidence, eob.patientOwesEvidence)
        evidence = [item for item in printed if item]
        if evidence:
            findings.append(
                Finding(
                    id=f"{CheckName.eob_mismatch}:total",
                    check=CheckName.eob_mismatch,
                    confidence=confidence,
                    title="Possible overcharge compared with your insurance",
                    explanation=(
                        f"The bill asks you to pay {money(due)}, but your insurance statement "
                        f"says you owe {money(owes)}. The difference of {money(due - owes)} "
                        f"may be an error.{caveat}"
                    ),
                    lineIds=[],
                    amountCents=due - owes,
                    evidence=evidence,
                )
            )
        else:
            reasons.append("Could not show where the two amounts are printed")
    return check_run(CheckName.eob_mismatch, reasons), findings
