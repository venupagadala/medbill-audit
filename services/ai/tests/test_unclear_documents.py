"""Documents that lack a value, read by the real reader and then checked."""

import pytest
from ai_fakes import COLUMNS, HEADING, Text, line, make_pdf
from medbill_ai.audit import run_checks
from medbill_ai.extract import extract_bill, extract_eob
from medbill_contracts.models import AuditResult

DATE, CODE, AMOUNT = "Date", "Code", "Amount"
# A duplicate, a pair in conflict and a high price, as far as each can be read.
ROWS = [
    ("2026-10-14", "DEMO-301", "Chest image", "1", "$500.00"),
    ("2026-10-14", "DEMO-301", "Chest image", "1", "$500.00"),
    ("2026-10-14", "DEMO-302", "Chest image, one view", "1", "$90.00"),
]
SHARES = ("$100.00", "$150.00", "$50.00")  # What the statement says is owed for each.
EOB_AT = (40.0, 110.0, 250.0, 330.0)
CHECKS = ("duplicate_charge", "eob_mismatch", "high_price", "code_conflict")


def total(y: float, label: str, amount: str) -> list[Text]:
    return [(300, y, label), (450, y, amount)]


# Neither document names a provider, so no match with the statement is sure.
def bill(without: str = "", due: bool = True) -> bytes:
    keep = [index for index, name in enumerate(HEADING) if name != without]
    page: list[Text] = []
    for number, values in enumerate([HEADING, *ROWS]):
        page += [(COLUMNS[i], 200 + 18 * number, values[i]) for i in keep]
    page += total(290, "Total charges", "$1,090.00") + total(299, "Adjustments", "$690.00")
    return make_pdf(page + (total(308, "Balance due", "$400.00") if due else []))


def statement(billed: bool = True, owes: bool = True) -> bytes:
    heading = ("Date", "Service", "Billed" if billed else "", "You owe")
    page = line(200, *heading, at=EOB_AT)
    for number, (row, share) in enumerate(zip(ROWS, SHARES, strict=True), start=1):
        day, _, service, _, amount = row
        page += line(200 + 18 * number, day, service, amount if billed else "", share, at=EOB_AT)
    return make_pdf(page + (total(290, "Total you owe", "$300.00") if owes else []))


def audit(bill_pdf: bytes, eob_pdf: bytes | None) -> AuditResult:
    read = extract_bill(bill_pdf)
    assert read.bill
    other = extract_eob(eob_pdf) if eob_pdf else None
    unclear = [*read.unclear, *(other.unclear if other else [])]
    return run_checks(read.bill, other.eob if other else None, unclear, rows_omitted=False)


def outcome(result: AuditResult) -> tuple[dict[str, str], dict[str, str]]:
    return (
        {run.check.value: run.status.value for run in result.checks},
        {f.check.value: f.confidence.value for f in result.findings},
    )


def test_the_whole_documents_are_compared() -> None:
    statuses, found = outcome(audit(bill(), statement()))
    assert statuses == dict.fromkeys(CHECKS, "completed")
    assert found == {
        "duplicate_charge": "medium",
        "eob_mismatch": "medium",
        "high_price": "low",
        "code_conflict": "medium",
    }


@pytest.mark.parametrize(
    ("without", "statuses", "found"),
    [
        # A table without amounts is read as a bill that is not itemized.
        (AMOUNT, ("not_run", "partial", "not_run", "not_run"), {"eob_mismatch": "low"}),
        (
            DATE,
            ("not_run", "partial", "completed", "not_run"),
            {"eob_mismatch": "low", "high_price": "low"},
        ),
        # Without codes, repeats are still found by their description, less surely.
        (
            CODE,
            ("completed", "completed", "not_run", "not_run"),
            {"duplicate_charge": "low", "eob_mismatch": "medium"},
        ),
        (
            "Qty",
            ("not_run", "completed", "not_run", "completed"),
            {"eob_mismatch": "medium", "code_conflict": "medium"},
        ),
    ],
)
def test_a_bill_column_that_is_missing(
    without: str, statuses: tuple[str, ...], found: dict[str, str]
) -> None:
    got_statuses, got_found = outcome(audit(bill(without), statement()))
    assert got_statuses == dict(zip(CHECKS, statuses, strict=True))
    assert got_found == found


def test_a_statement_without_billed_amounts_is_compared_unsurely() -> None:
    statuses, found = outcome(audit(bill(), statement(billed=False)))
    assert statuses["eob_mismatch"] == "partial" and found["eob_mismatch"] == "low"


@pytest.mark.parametrize(("due", "owes"), [(False, True), (True, False)])
def test_without_what_the_patient_owes_nothing_is_compared(due: bool, owes: bool) -> None:
    statuses, found = outcome(audit(bill(due=due), statement(owes=owes)))
    assert statuses["eob_mismatch"] == "not_run" and "eob_mismatch" not in found


def test_without_a_statement_nothing_is_compared_with_it() -> None:
    statuses, found = outcome(audit(bill(), None))
    assert statuses["eob_mismatch"] == "not_run" and "eob_mismatch" not in found
