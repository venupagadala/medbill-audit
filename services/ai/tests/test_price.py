import pytest
from check_builders import line, unread
from medbill_ai.price import check_prices
from medbill_contracts.models import BillLine, UnclearField

PRICES = {"DEMO-301": 1000}


def judged(
    *lines: BillLine, unclear: list[UnclearField] | None = None
) -> tuple[str, list[str], str | None]:
    run, findings = check_prices(list(lines), PRICES, unclear or [])
    return run.status.value, [f.lineIds[0] for f in findings], run.reason


@pytest.mark.parametrize(("cents", "flagged"), [(6000, []), (6001, ["bill-1"])])
def test_only_more_than_three_times_the_price_of_all_units_is_flagged(
    cents: int, flagged: list[str]
) -> None:
    assert judged(line(1, units=2, chargeCents=cents)) == ("completed", flagged, None)


def test_the_finding_says_a_high_price_is_not_proof() -> None:
    [finding] = check_prices([line(1, chargeCents=123456)], PRICES, [])[1]
    assert finding.id == "high_price:bill-1" and finding.title == "Possible high price"
    assert finding.confidence == "low" and finding.amountCents is None
    assert "$1,234.56" in finding.explanation and "not proof of an error" in finding.explanation


def test_lines_without_a_reference_price_are_counted() -> None:
    status, flagged, reason = judged(line(1), line(2, code="DEMO-901"), line(3, code=None))
    assert (status, flagged) == ("partial", ["bill-1"])
    assert reason == "Skipped 2 lines with no reference price"


def test_only_unpriced_lines_means_the_check_did_not_run() -> None:
    assert judged(line(1, code="DEMO-901")) == (
        "not_run",
        [],
        "Skipped 1 line with no reference price",
    )
    assert judged()[0] == "not_run" and judged()[2]


@pytest.mark.parametrize("field", ["code", "units", "chargeCents"])
def test_an_unread_value_is_not_judged(field: str) -> None:
    for a_line, unclear in (
        (line(1, **{field: None}), unread(f"/bill/lines/0/{field}")),
        (line(1), unread(f"/bill/lines/0/{field}")),
    ):
        status, flagged, reason = judged(a_line, unclear=unclear)
        assert (status, flagged) == ("not_run", []) and reason
    assert judged(line(1, **{field: None}), line(2, chargeCents=10))[0] == "partial"


def test_a_free_line_is_never_high() -> None:
    assert judged(line(1, chargeCents=0)) == ("completed", [], None)


def test_a_credit_with_nothing_to_reverse_is_reported_and_never_high() -> None:
    status, flagged, reason = judged(line(1, chargeCents=-99000))
    assert (status, flagged) == ("not_run", [])
    assert reason == "Could not match 1 credit on the bill to a charge"


def test_every_unmatched_credit_is_counted() -> None:
    reason = judged(line(1, chargeCents=-900), line(2, chargeCents=-800))[2]
    assert reason == "Could not match 2 credits on the bill to a charge"


def test_a_reversed_charge_is_not_flagged_and_only_one_copy_is_taken_back() -> None:
    assert judged(line(1), line(2, chargeCents=-14000))[1] == []
    assert judged(line(1), line(2), line(3, chargeCents=-14000))[1] == ["bill-1"]


def test_omitted_rows_make_it_partial() -> None:
    assert judged(line(1), unclear=unread("/bill/lines/-"))[0] == "partial"


UNAPPLIED = "credit on the bill may belong to"
UNMATCHED = "Could not match 1 credit on the bill to a charge"


def credit(**changes: object) -> BillLine:
    return line(2, **{"chargeCents": -14000, **changes})


@pytest.mark.parametrize(
    ("number", "field"), [(1, "description"), (1, "serviceTime"), (2, "description")]
)
def test_an_unread_value_that_is_not_compared_does_not_stop_a_reversal(
    number: int, field: str
) -> None:
    lines = [line(1), credit()]
    setattr(lines[number - 1], field, None)
    status, flagged, _ = judged(*lines, unclear=unread(f"/bill/lines/{number - 1}/{field}"))
    assert (status, flagged) == ("completed", [])


def test_a_reversal_ignores_the_time() -> None:
    assert judged(line(1), credit(serviceTime="08:00"))[1] == []


@pytest.mark.parametrize("field", ["units", "code", "serviceDate", "modifiers"])
def test_a_charge_that_an_unreadable_credit_may_belong_to_is_not_flagged(field: str) -> None:
    status, flagged, reason = judged(
        line(1), credit(**{field: None}), unclear=unread(f"/bill/lines/1/{field}")
    )
    assert (status, flagged) == ("partial", [])
    assert reason and UNAPPLIED in reason


def test_a_description_is_compared_when_there_is_no_code() -> None:
    lines = [line(1, code=None), credit(code=None)]
    assert judged(*lines) == ("completed", [], None)
    reason = judged(*lines, unclear=unread("/bill/lines/1/description"))[2]
    assert reason and UNMATCHED in reason


def test_a_partial_credit_holds_back_the_charge() -> None:
    status, flagged, reason = judged(line(1), credit(chargeCents=-6000))
    assert (status, flagged) == ("partial", []) and reason and UNAPPLIED in reason


@pytest.mark.parametrize("change", [{"code": "DEMO-302"}, {"serviceDate": "2026-10-15"}])
def test_a_credit_for_something_else_holds_back_nothing(change: dict[str, object]) -> None:
    assert judged(line(1), credit(chargeCents=-1, **change)) == ("partial", ["bill-1"], UNMATCHED)


def test_a_bill_of_only_an_unreadable_credit_is_not_completed() -> None:
    status, _, reason = judged(
        credit(code=None, units=None), unclear=unread("/bill/lines/0/code", "/bill/lines/0/units")
    )
    assert status == "not_run" and reason == UNMATCHED


def test_reasons_tell_missing_from_unread() -> None:
    assert (
        judged(line(1), line(2, units=None))[2] == "The code, units or amount is missing on 1 line"
    )
    assert judged(line(1), line(2, units=None), unclear=unread("/bill/lines/1/units"))[2] == (
        "Could not read the code, units or amount of 1 line"
    )


def test_an_unread_value_on_the_statement_is_not_one_on_the_bill() -> None:
    assert judged(line(1), unclear=unread("/eob/lines/0/code")) == ("completed", ["bill-1"], None)


def test_a_discount_with_its_own_description_hides_nothing() -> None:
    discount = credit(code=None, description="Self-pay discount", chargeCents=-500)
    status, flagged, reason = judged(line(1), discount)
    assert (status, flagged) == ("partial", ["bill-1"])
    assert reason == UNMATCHED


def test_a_credit_with_no_code_holds_back_the_charge_it_describes() -> None:
    same = credit(code=None, description=" chest  IMAGE ", chargeCents=-500)
    status, flagged, reason = judged(line(1), same)
    assert (status, flagged) == ("partial", []) and reason and UNAPPLIED in reason


@pytest.mark.parametrize(
    ("description", "paths"),
    [(None, []), (None, ["description"]), ("Self-pay discount", ["description"])],
)
def test_a_credit_with_no_code_or_readable_description_holds_back_the_charge(
    description: str | None, paths: list[str]
) -> None:
    unknown = credit(code=None, description=description, chargeCents=-500)
    unclear = unread(*[f"/bill/lines/1/{name}" for name in paths])
    status, flagged, reason = judged(line(1), unknown, unclear=unclear)
    assert (status, flagged) == ("partial", []) and reason and UNAPPLIED in reason


def test_a_coded_credit_holds_back_its_code_whatever_the_description() -> None:
    other_words = credit(description="Adjustment", chargeCents=-500)
    assert judged(line(1), other_words)[1] == []


def test_a_credit_with_an_unread_code_is_not_narrowed_by_its_description() -> None:
    unknown = credit(code=None, description="Adjustment", chargeCents=-500)
    assert judged(line(1), unknown, unclear=unread("/bill/lines/1/code"))[1] == []


def test_an_unread_amount_is_not_taken_as_a_credit() -> None:
    status, flagged, _ = judged(line(1), credit(), unclear=unread("/bill/lines/1/chargeCents"))
    assert (status, flagged) == ("partial", ["bill-1"])


@pytest.mark.parametrize(
    "description", ["Reversal of charge", "Self-pay discount"], ids=["reversal", "discount"]
)
def test_an_uncoded_credit_for_exactly_the_charge_holds_it_back_whatever_its_wording(
    description: str,
) -> None:
    status, flagged, reason = judged(line(1), credit(code=None, description=description))
    assert (status, flagged) == ("partial", []) and reason and UNAPPLIED in reason


def test_an_exact_uncoded_credit_of_another_day_holds_back_nothing() -> None:
    other = credit(code=None, description="Reversal of charge", serviceDate="2026-10-15")
    assert judged(line(1), other)[1] == ["bill-1"]
