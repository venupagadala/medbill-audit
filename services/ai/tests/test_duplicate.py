from pathlib import Path

import pytest
from check_builders import line
from medbill_ai.duplicate import check_duplicates
from medbill_contracts.models import Bill, BillLine, UnclearField

SAMPLE = Path(__file__).parents[3] / "data/samples/er-001/bill.json"


def found(*lines: BillLine) -> list[tuple[list[str], str, int | None]]:
    return [
        (f.lineIds, f.confidence.value, f.amountCents) for f in check_duplicates(list(lines))[1]
    ]


def test_sample_bill_has_exactly_the_planted_duplicate() -> None:
    run, findings = check_duplicates(Bill.model_validate_json(SAMPLE.read_text()).lines)
    assert run.status == "completed" and run.reason is None
    assert [(f.lineIds, f.confidence, f.amountCents) for f in findings] == [
        (["bill-6", "bill-7"], "high", 14000)
    ]


def test_any_difference_in_the_charge_means_no_finding() -> None:
    for change in (
        {"code": "DEMO-302"},
        {"code": None},
        {"serviceDate": "2026-10-15"},
        {"serviceTime": "22:10"},
        {"units": 2},
        {"chargeCents": 14001},
        {"modifiers": ["M1"]},
    ):
        assert found(line(1), line(2, **change)) == [], change


def test_modifier_order_does_not_matter() -> None:
    pair = line(1, modifiers=["M1", "M2"]), line(2, modifiers=["M2", "M1"])
    assert found(*pair) == [(["bill-1", "bill-2"], "high", 14000)]


def test_lines_that_both_lack_a_time_match_with_less_confidence() -> None:
    pair = line(1, serviceTime=None), line(2, serviceTime=None)
    assert found(*pair) == [(["bill-1", "bill-2"], "medium", 14000)]


@pytest.mark.parametrize("field", ["serviceTime", "code"])
def test_a_value_on_only_one_line_is_not_a_match_and_is_partial(field: str) -> None:
    run, findings = check_duplicates([line(1), line(2, **{field: None})])
    assert findings == []
    assert run.status == "partial" and run.reason


@pytest.mark.parametrize("field", ["serviceDate", "units", "chargeCents"])
def test_a_line_missing_a_compared_value_is_not_judged(field: str) -> None:
    run, findings = check_duplicates([line(1), line(2), line(3, **{field: None})])
    assert [f.lineIds for f in findings] == [["bill-1", "bill-2"]]
    assert run.status == "partial" and run.reason


@pytest.mark.parametrize("field", ["serviceTime", "modifiers", "code"])
def test_lines_with_an_unread_value_are_never_equal(field: str) -> None:
    unclear = [
        UnclearField(path=f"/bill/lines/{index}/{field}", reason="unreadable") for index in (0, 1)
    ]
    blank: dict[str, object] = {field: None}
    run, findings = check_duplicates([line(1, **blank), line(2, **blank)], unclear)
    assert findings == []
    assert run.status != "completed"


def test_three_copies_put_two_charges_in_question() -> None:
    assert found(line(1), line(2), line(3))[0][2] == 28000


def test_a_line_at_another_time_is_not_part_of_the_finding() -> None:
    lines = line(1), line(2), line(3, serviceTime="22:10")
    assert found(*lines) == [(["bill-1", "bill-2"], "high", 14000)]


def test_a_reversal_cancels_one_copy() -> None:
    assert found(line(1), line(2), line(3, chargeCents=-14000)) == []


def test_omitted_rows_make_the_check_partial_and_no_lines_not_run() -> None:
    omitted = [UnclearField(path="/bill/lines/-", reason="omitted")]
    partial, _ = check_duplicates([line(1)], omitted)
    assert partial.status == "partial" and partial.reason
    skipped, _ = check_duplicates([])
    assert skipped.status == "not_run" and skipped.reason


def test_an_unread_value_that_is_not_compared_keeps_the_match() -> None:
    unclear = [UnclearField(path="/bill/lines/0/description", reason="unreadable")]
    run, findings = check_duplicates([line(1, description=None), line(2)], unclear)
    assert run.status == "completed" and len(findings) == 1


@pytest.mark.parametrize("field", ["units", "serviceTime", "serviceDate"])
def test_an_unreadable_credit_leaves_a_duplicate_unsure(field: str) -> None:
    credit = line(3, chargeCents=-14000, **{field: None})
    unclear = [UnclearField(path=f"/bill/lines/2/{field}", reason="unreadable")]
    run, findings = check_duplicates([line(1), line(2), credit], unclear)
    assert run.status == "partial"
    assert [f.confidence for f in findings] == ["low"]
    assert "credit that could not be matched" in findings[0].explanation


def test_an_unreadable_credit_for_another_code_changes_nothing() -> None:
    credit = line(3, code="DEMO-302", chargeCents=-14000, units=None)
    assert found(line(1), line(2), credit) == [(["bill-1", "bill-2"], "high", 14000)]


@pytest.mark.parametrize(
    "change",
    [{"code": None}, {"chargeCents": -13000}, {"units": 2}],
    ids=["no code", "partial", "other units"],
)
def test_a_credit_that_reverses_nothing_leaves_a_duplicate_unsure(
    change: dict[str, object],
) -> None:
    credit = line(3, **{"chargeCents": -14000, **change})
    run, findings = check_duplicates([line(1), line(2), credit])
    assert [f.confidence for f in findings] == ["low"]
    assert "credit that could not be matched" in findings[0].explanation
    assert run.status == "partial" and run.reason
    assert "Could not match 1 credit on the bill to a charge" in run.reason


def test_a_discount_with_its_own_description_keeps_a_duplicate_sure() -> None:
    discount = line(3, code=None, description="Self-pay discount", chargeCents=-500)
    run, findings = check_duplicates([line(1), line(2), discount])
    assert [f.confidence for f in findings] == ["high"]
    assert run.status == "partial"


def test_a_credit_may_belong_to_any_line_of_a_duplicate() -> None:
    credit = line(3, code=None, description="Chest film", chargeCents=-500)
    _, findings = check_duplicates([line(1), line(2, description="Chest film"), credit])
    assert [f.confidence for f in findings] == ["low"]


@pytest.mark.parametrize("value", [None, "99000"])
def test_only_a_charge_total_that_was_read_shows_a_line_may_be_missing(value: str | None) -> None:
    unclear = [UnclearField(path="/bill/totals/chargesCents", value=value, reason="x")]
    run, _ = check_duplicates([line(1)], unclear)
    assert run.status == ("partial" if value else "completed")


def test_a_reworded_credit_for_exactly_the_charge_leaves_a_duplicate_unsure() -> None:
    credit = line(3, code=None, description="Reversal of charge", chargeCents=-14000)
    run, findings = check_duplicates([line(1), line(2), credit])
    assert run.status == "partial"
    assert [f.confidence for f in findings] == ["low"]
    assert "A credit that could not be matched" in findings[0].explanation
