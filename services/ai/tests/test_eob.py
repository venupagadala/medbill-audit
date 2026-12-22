import pytest
from check_builders import EVIDENCE, bill, eob, eob_line, line, unread
from medbill_ai.eob import check_eob
from medbill_contracts.models import Bill, Eob, UnclearField


def judged(
    a_bill: Bill, a_statement: Eob | None, unclear: list[UnclearField] | None = None
) -> tuple[str, list[tuple[str, int | None]]]:
    run, findings = check_eob(a_bill, a_statement, unclear or [])
    assert (run.reason is None) == (run.status == "completed")
    return run.status.value, [(f.confidence.value, f.amountCents) for f in findings]


def test_the_difference_is_the_amount_and_full_matching_is_sure() -> None:
    run, findings = check_eob(bill(line(1)), eob(eob_line(1)), [])
    assert run.status == "completed"
    [finding] = findings
    assert (finding.amountCents, finding.confidence, finding.lineIds) == (2000, "high", [])
    assert finding.id == "eob_mismatch:total" and finding.evidence == [EVIDENCE, EVIDENCE]
    assert "$50.00" in finding.explanation and "$30.00" in finding.explanation
    assert "may be an error" in finding.explanation


@pytest.mark.parametrize("owes", [5000, 9000])
def test_a_bill_asking_no_more_than_the_statement_is_not_a_problem(owes: int) -> None:
    assert judged(bill(line(1)), eob(eob_line(1), owes=owes)) == ("completed", [])


@pytest.mark.parametrize("due", [0, -500])
def test_a_bill_that_asks_for_nothing_is_not_a_problem(due: int) -> None:
    assert judged(bill(line(1), due=due), eob(eob_line(1), owes=-1000)) == ("completed", [])


def test_other_wording_on_the_statement_is_less_sure() -> None:
    statement = eob(eob_line(1, description="Imaging"))
    assert judged(bill(line(1)), statement) == ("completed", [("medium", 2000)])


def test_credits_reversals_and_free_lines_need_no_match() -> None:
    a_bill = bill(
        line(1),
        line(2, code="DEMO-302", chargeCents=0),
        line(3, code="DEMO-401", chargeCents=700),
        line(4, code="DEMO-401", chargeCents=-700),
        line(5, code="DEMO-901", chargeCents=-250),
    )
    reversed_on_statement = eob(
        eob_line(1),
        eob_line(2, billedCents=900),
        eob_line(3, billedCents=-900),
        eob_line(4, billedCents=0),
    )
    assert judged(a_bill, reversed_on_statement) == ("completed", [("high", 2000)])


def test_a_statement_covering_only_some_lines_is_unsure_and_says_so() -> None:
    a_bill = bill(line(1), line(2, chargeCents=900))
    run, findings = check_eob(a_bill, eob(eob_line(1)), [])
    assert run.status == "partial"
    assert [f.confidence for f in findings] == ["low"]
    assert "may not cover the same services" in findings[0].explanation


@pytest.mark.parametrize("change", [{"serviceDate": "2026-09-01"}, {"billedCents": 999}])
def test_a_statement_for_other_services_is_not_compared(change: dict[str, object]) -> None:
    assert judged(bill(line(1)), eob(eob_line(1, **change))) == ("not_run", [])


def test_another_provider_is_compared_only_if_every_line_matches() -> None:
    a_bill = bill(line(1), line(2, chargeCents=900), provider="Valley Hospital")
    other = eob(eob_line(1), provider="Lakeside Imaging")
    assert judged(a_bill, other) == ("not_run", [])
    full = eob(eob_line(1), eob_line(2, billedCents=900), provider="Lakeside Imaging")
    assert judged(a_bill, full) == ("completed", [("medium", 2000)])


def test_punctuation_and_case_do_not_make_another_provider() -> None:
    a_bill = bill(line(1), provider="Valley Hospital, Inc.")
    statement = eob(eob_line(1), provider="VALLEY HOSPITAL INC")
    assert judged(a_bill, statement) == ("completed", [("high", 2000)])


def test_a_missing_or_unreadable_statement_does_not_run() -> None:
    assert judged(bill(line(1)), None) == ("not_run", [])
    run, _ = check_eob(bill(line(1)), None, unread("/eob"))
    assert run.reason == "The insurance statement could not be read"


def test_an_absent_or_unconfirmed_total_is_never_compared() -> None:
    assert judged(bill(line(1), due=None), eob(eob_line(1))) == ("not_run", [])
    assert judged(bill(line(1)), eob(eob_line(1), owes=None)) == ("not_run", [])
    for path in ("/bill/totals/patientDueCents", "/eob/patientOwesCents"):
        assert judged(bill(line(1)), eob(eob_line(1)), unread(path)) == ("not_run", []), path


@pytest.mark.parametrize(
    "path",
    [
        "/bill/lines/0/chargeCents",
        "/bill/lines/0/serviceDate",
        "/eob/lines/0/billedCents",
        "/bill/lines/-",
        "/eob/lines/-",
    ],
)
def test_unread_lines_leave_the_match_unsure(path: str) -> None:
    result = judged(bill(line(1)), eob(eob_line(1)), unread(path))
    assert result == ("partial", [("low", 2000)])


def test_without_lines_only_the_totals_are_compared_and_unsurely() -> None:
    assert judged(bill(), eob(eob_line(1))) == ("partial", [("low", 2000)])
    assert judged(bill(line(1)), eob()) == ("partial", [("low", 2000)])


def test_without_any_evidence_there_is_no_finding() -> None:
    a_bill = bill(line(1))
    a_bill.totals.patientDueEvidence = None
    statement = eob(eob_line(1))
    statement.patientOwesEvidence = None
    assert judged(a_bill, statement) == ("partial", [])
