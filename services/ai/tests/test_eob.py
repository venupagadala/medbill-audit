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


def test_another_provider_with_every_line_matching_is_less_sure() -> None:
    a_bill = bill(line(1), line(2, chargeCents=900), provider="Valley Hospital")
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


@pytest.mark.parametrize("unclear", [[], ["/bill/lines/0/description", "/eob/lines/0/description"]])
def test_missing_descriptions_never_confirm_a_match(unclear: list[str]) -> None:
    a_bill = bill(line(1, description=None))
    statement = eob(eob_line(1, description=None))
    assert judged(a_bill, statement, unread(*unclear)) == ("completed", [("medium", 2000)])


@pytest.mark.parametrize("path", ["/bill/lines/0/description", "/eob/lines/0/description"])
def test_an_unread_description_never_confirms_a_match(path: str) -> None:
    result = judged(bill(line(1)), eob(eob_line(1)), unread(path))
    assert result == ("completed", [("medium", 2000)])


@pytest.mark.parametrize("credit", [0, -4000])
def test_grouped_rows_with_the_same_total_for_a_date_are_compared_unsurely(credit: int) -> None:
    a_bill = bill(
        line(1, chargeCents=10000), line(2, chargeCents=5000), line(3, chargeCents=credit)
    )
    statement = eob(eob_line(1, billedCents=15000 + credit))
    assert judged(a_bill, statement) == ("partial", [("low", 2000)])


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Valley Hospital", "The Valley Hospital"),
        ("Valley Hospital, Inc.", "Valley Hospital"),
        ("Valley Hospital L.L.C.", "Valley Hospital"),
        ("St. Mary's Hospital", "St Marys Hospital"),
        ("Valley Hospital & Clinic", "Valley Hospital and Clinic"),
    ],
)
def test_usual_ways_of_writing_a_name_are_one_provider(first: str, second: str) -> None:
    a_bill = bill(line(1), line(2, chargeCents=900), provider=first)
    run, _ = check_eob(a_bill, eob(eob_line(1), provider=second), [])
    assert run.reason and "provider" not in run.reason


def test_a_different_name_with_some_lines_matching_is_unsure_and_says_so() -> None:
    a_bill = bill(line(1), line(2, chargeCents=900), provider="Valley Hospital")
    run, findings = check_eob(a_bill, eob(eob_line(1), provider="Lakeside Imaging"), [])
    assert run.status == "partial" and run.reason and "different provider" in run.reason
    assert [f.confidence for f in findings] == ["low"]
    assert "may name a different provider" in findings[0].explanation


def test_a_different_name_with_no_lines_matching_is_not_compared() -> None:
    a_bill = bill(line(1), line(2, chargeCents=900), provider="Valley Hospital")
    statement = eob(eob_line(1, billedCents=14900), provider="Lakeside Imaging")
    assert judged(a_bill, statement) == ("not_run", [])


def test_a_credit_on_the_statement_never_raises_the_amount_above_the_bill() -> None:
    run, findings = check_eob(bill(line(1)), eob(eob_line(1), owes=-1000), [])
    assert [f.amountCents for f in findings] == [5000]
    explanation = findings[0].explanation
    assert "nothing for you to pay" in explanation and "credit of $10.00" in explanation
    assert "difference of $50.00" in explanation


@pytest.mark.parametrize(
    ("a_bill", "statement", "path"),
    [
        (bill(line(1), due=None), eob(eob_line(1)), "/bill/totals/patientDueCents"),
        (bill(line(1)), eob(eob_line(1), owes=None), "/eob/patientOwesCents"),
    ],
)
def test_a_total_is_missing_or_could_not_be_read(a_bill: Bill, statement: Eob, path: str) -> None:
    absent, _ = check_eob(a_bill, statement, [])
    unreadable, _ = check_eob(a_bill, statement, unread(path))
    assert absent.reason and absent.reason.endswith("is missing")
    assert unreadable.reason and unreadable.reason.endswith("could not be read")


def test_an_unread_line_keeps_other_services_from_being_assumed() -> None:
    a_bill = bill(line(1), line(2, chargeCents=None))
    statement = eob(eob_line(1, serviceDate="2026-01-01"))
    result = judged(a_bill, statement, unread("/bill/lines/1/chargeCents"))
    assert result == ("partial", [("low", 2000)])


@pytest.mark.parametrize(("matching", "status"), [(2, "partial"), (1, "not_run")])
def test_under_another_name_half_the_longer_list_must_match(matching: int, status: str) -> None:
    a_bill = bill(line(1, chargeCents=100), line(2, chargeCents=200), provider="Valley Hospital")
    amounts = [100, 200][:matching] + [900, 901, 902, 903][: 4 - matching]
    lines = [eob_line(n, billedCents=cents) for n, cents in enumerate(amounts, 1)]
    statement = eob(*lines, provider="Lakeside Imaging")
    assert judged(a_bill, statement)[0] == status


def test_under_another_name_totals_alone_are_not_compared() -> None:
    a_bill = bill(provider="Valley Hospital")
    assert judged(a_bill, eob(provider="Lakeside Imaging")) == ("not_run", [])


def test_a_date_that_nets_to_nothing_does_not_count_as_agreeing() -> None:
    a_bill = bill(
        line(1),
        line(2, serviceDate="2026-10-15", chargeCents=900),
        line(3, serviceDate="2026-10-15", chargeCents=-900),
    )
    assert judged(a_bill, eob(eob_line(1, billedCents=999))) == ("not_run", [])


@pytest.mark.parametrize("name", ["allowedCents", "planPaidCents", "patientOwesCents"])
def test_an_amount_that_was_read_and_doubted_is_never_high_confidence(name: str) -> None:
    statement = eob(eob_line(1, **{name: 99000}))
    result = judged(bill(line(1)), statement, unread(f"/eob/lines/0/{name}"))
    assert result == ("completed", [("medium", 2000)])


def test_an_amount_that_is_not_printed_does_not_lower_the_confidence() -> None:
    result = judged(bill(line(1)), eob(eob_line(1)), unread("/eob/lines/0/allowedCents"))
    assert result == ("completed", [("high", 2000)])


@pytest.mark.parametrize("path", ["/bill/provider", "/eob/provider"])
def test_an_unread_provider_name_is_never_high_confidence(path: str) -> None:
    result = judged(bill(line(1)), eob(eob_line(1)), unread(path))
    assert result == ("completed", [("medium", 2000)])


@pytest.mark.parametrize("name", ["chargesCents", "adjustmentsCents"])
def test_an_unread_bill_total_is_never_high_confidence(name: str) -> None:
    result = judged(bill(line(1)), eob(eob_line(1)), unread(f"/bill/totals/{name}"))
    assert result == ("completed", [("medium", 2000)])
