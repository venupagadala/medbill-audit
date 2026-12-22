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


@pytest.mark.parametrize("cents", [0, -99000])
def test_free_lines_and_credits_are_never_high(cents: int) -> None:
    assert judged(line(1, chargeCents=cents)) == ("completed", [], None)


def test_a_reversed_charge_is_not_flagged_and_only_one_copy_is_taken_back() -> None:
    assert judged(line(1), line(2, chargeCents=-14000))[1] == []
    assert judged(line(1), line(2), line(3, chargeCents=-14000))[1] == ["bill-1"]


def test_omitted_rows_make_it_partial() -> None:
    assert judged(line(1), unclear=unread("/bill/lines/-"))[0] == "partial"
