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


# Unread, these leave room for another provider or a misread bill.
_DOUBTFUL = {
    "/bill/provider",
    "/eob/provider",
    "/bill/totals/chargesCents",
    "/bill/totals/adjustmentsCents",
}
_OTHER_AMOUNTS = {"allowedCents", "planPaidCents", "patientOwesCents"}
COMPANY_ENDINGS = {"inc", "incorporated", "llc", "ltd", "corp", "pllc"}


def _name(provider: str | None) -> list[str]:
    """The words of a name, without what different documents write differently."""
    plain = re.sub(r"[.'\u2019]", "", (provider or "").casefold()).replace("&", " and ")
    name = re.findall(r"\w+", plain)
    if name[:1] == ["the"]:
        name = name[1:]
    while name and name[-1] in COMPANY_ENDINGS:
        name = name[:-1]
    return name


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
            description = None if "description" in bad else words(line.description)
            services.append((line.serviceDate, line.chargeCents, description))
    return services, whole


def _eob_services(eob: Eob, unclear: list[UnclearField]) -> tuple[list[Service], bool]:
    unread = unread_values([line.id for line in eob.lines], unclear, "eob")
    services, whole = [], not rows_missing(unclear, "eob")
    reversals: Counter[tuple[date, int]] = Counter()
    for line in eob.lines:
        bad = unread.get(line.id, set())
        unreadable = bad & {"serviceDate", "billedCents"}
        if unreadable or line.serviceDate is None or line.billedCents is None:
            whole = False
        elif line.billedCents > 0:
            description = None if "description" in bad else words(line.description)
            services.append((line.serviceDate, line.billedCents, description))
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


def _a_date_agrees(bill: Bill, eob: Eob) -> bool:
    """Whether the charges of one date, less credits, add up alike on both documents."""
    charged: Counter[date | None] = Counter()
    covered: Counter[date | None] = Counter()
    for line in bill.lines:
        charged[line.serviceDate] += line.chargeCents or 0
    for item in eob.lines:
        covered[item.serviceDate] += item.billedCents or 0
    return any(total > 0 and covered[day] == total for day, total in charged.items())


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
    # Under another name, only a statement that largely lists the same services is compared.
    if other_provider and (not paired or 2 * paired < max(len(charged), len(covered))):
        return not_run("The insurance statement names a different provider")
    # One side may group into one row what the other lists line by line.
    if whole and charged and covered and not paired and not _a_date_agrees(bill, eob):
        return not_run("The insurance statement seems to be for other services")

    due = None if "/bill/totals/patientDueCents" in paths else bill.totals.patientDueCents
    owes = None if "/eob/patientOwesCents" in paths else eob.patientOwesCents
    if due is None:
        state = "could not be read" if "/bill/totals/patientDueCents" in paths else "is missing"
        return not_run(f"The amount the bill asks you to pay {state}")
    if owes is None:
        state = "could not be read" if "/eob/patientOwesCents" in paths else "is missing"
        return not_run(f"The amount you owe on the insurance statement {state}")

    # An amount that was read and then doubted means columns may have been mistaken.
    names_by_id = unread_values([line.id for line in eob.lines], unclear, "eob")
    doubted = any(
        getattr(line, name, None) is not None
        for line in eob.lines
        for name in names_by_id.get(line.id, set()) & _OTHER_AMOUNTS
    )
    reasons = []
    caveat = ""
    if not same:
        confidence = Confidence.low
        reasons.append("Could not match every charge on the bill to the insurance statement")
        caveat = (
            " The two may not cover the same services, so check that before you dispute anything."
        )
        if other_provider:
            reasons.append("The insurance statement may name a different provider")
            caveat += " The statement may name a different provider."
    # A line without a description never confirms a match.
    elif (
        doubted
        or other_provider
        or paths & _DOUBTFUL
        or _shared([s for s in charged if s[2]], covered, 3) < paired
    ):
        confidence = Confidence.medium
    else:
        confidence = Confidence.high

    findings: list[Finding] = []
    # The bill may ask for nothing, or hold a credit: then there is nothing to overpay.
    owed = max(owes, 0)  # A credit on the statement means there is nothing to pay.
    if due > owed:
        printed = (bill.totals.patientDueEvidence, eob.patientOwesEvidence)
        evidence = [item for item in printed if item]
        says = (
            f"says you owe {money(owes)}"
            if owes >= 0
            else f"shows nothing for you to pay (it lists a credit of {money(-owes)})"
        )
        if evidence:
            findings.append(
                Finding(
                    id=f"{CheckName.eob_mismatch}:total",
                    check=CheckName.eob_mismatch,
                    confidence=confidence,
                    title="Possible overcharge compared with your insurance",
                    explanation=(
                        f"The bill asks you to pay {money(due)}, but your insurance statement "
                        f"{says}. The difference of {money(due - owed)} may be an error.{caveat}"
                    ),
                    lineIds=[],
                    amountCents=due - owed,
                    evidence=evidence,
                )
            )
        else:
            reasons.append("Could not show where the two amounts are printed")
    return check_run(CheckName.eob_mismatch, reasons), findings
