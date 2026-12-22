from pathlib import Path

import pytest
from medbill_ai.duplicate import check_duplicates
from medbill_contracts.models import (
    Bill,
    BillLine,
    Box,
    DocumentKind,
    Evidence,
    UnclearField,
)

SAMPLE = Path(__file__).parents[3] / "data/samples/er-001/bill.json"
EVIDENCE = Evidence(document=DocumentKind.bill, page=1, box=Box(x0=0, y0=0, x1=1, y1=1))


def line(number: int, **changes: object) -> BillLine:
    values: dict[str, object] = {
        "id": f"bill-{number}",
        "serviceDate": "2026-10-14",
        "serviceTime": "19:05",
        "code": "DEMO-301",
        "description": "Chest image",
        "units": 1,
        "chargeCents": 14000,
        "evidence": EVIDENCE,
    }
    return BillLine.model_validate({**values, **changes})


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
