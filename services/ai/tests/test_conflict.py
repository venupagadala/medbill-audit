from datetime import date

import pytest
from check_builders import line, unread
from medbill_ai.codeset import Rule
from medbill_ai.conflict import check_conflicts
from medbill_contracts.models import BillLine, UnclearField


def rule(code: str, includes: str, **changes: object) -> Rule:
    values: dict[str, object] = {
        "code": code,
        "includes": includes,
        "effectiveFrom": "2026-01-01",
        "effectiveTo": None,
        "modifierAllowed": True,
        "reason": "One includes the other.",
    }
    return Rule.model_validate({**values, **changes})


def pair(**changes: object) -> list[BillLine]:
    """The main service and the one it includes, changed on the second."""
    return [line(1, code="A"), line(2, **{"code": "B", "chargeCents": 900, **changes})]


def judged(
    lines: list[BillLine], *rules: Rule, unclear: list[UnclearField] | None = None
) -> tuple[str, list[tuple[list[str], int | None]]]:
    run, findings = check_conflicts(lines, list(rules) or [rule("A", "B")], unclear or [])
    assert (run.reason is None) == (run.status == "completed")
    return run.status.value, [(f.lineIds, f.amountCents) for f in findings]


FOUND = ("completed", [(["bill-1", "bill-2"], 900)])
NOTHING: tuple[str, list[object]] = ("completed", [])


def test_both_codes_on_one_day_are_flagged_with_the_included_charge() -> None:
    assert judged(pair()) == FOUND
    assert judged(pair(serviceTime="23:00")) == FOUND
    [finding] = check_conflicts(pair(), [rule("A", "B")], [])[1]
    assert finding.id == "code_conflict:bill-1+bill-2" and finding.confidence == "medium"
    assert finding.title.startswith("Possible") and "may be an error" in finding.explanation


def test_different_days_are_no_conflict() -> None:
    assert judged(pair(serviceDate="2026-10-15")) == NOTHING


@pytest.mark.parametrize(
    ("start", "end", "applies"),
    [
        ("2026-10-14", None, True),
        ("2026-10-15", None, False),
        ("2026-01-01", "2026-10-14", True),
        ("2026-01-01", "2026-10-13", False),
    ],
)
def test_the_rule_must_be_in_force_on_the_service_date(
    start: str, end: str | None, applies: bool
) -> None:
    limited = rule("A", "B", effectiveFrom=date.fromisoformat(start), effectiveTo=end)
    assert judged(pair(), limited) == (FOUND if applies else NOTHING)


@pytest.mark.parametrize("modifier", ["M1", "m2"])
@pytest.mark.parametrize("marked", [0, 1])
def test_a_modifier_on_either_line_excuses_only_where_allowed(modifier: str, marked: int) -> None:
    lines = pair()
    lines[marked].modifiers = [modifier]
    assert judged(lines) == NOTHING
    assert judged(lines, rule("A", "B", modifierAllowed=False)) == FOUND


def test_another_modifier_excuses_nothing() -> None:
    assert judged(pair(modifiers=["ZZ"])) == FOUND


def test_a_pair_billed_twice_is_one_finding_for_both_included_charges() -> None:
    lines = [*pair(), line(3, code="A"), line(4, code="B", chargeCents=900)]
    assert judged(lines) == ("completed", [(["bill-1", "bill-3", "bill-2", "bill-4"], 1800)])


def test_three_codes_in_conflict_count_each_included_charge_once() -> None:
    lines = [*pair(), line(3, code="C", chargeCents=300)]
    rules = rule("A", "B"), rule("B", "C"), rule("A", "C")
    assert judged(lines, *rules) == (
        "completed",
        [(["bill-1", "bill-2"], 900), (["bill-2", "bill-3"], 300)],
    )


@pytest.mark.parametrize("cents", [0, -900])
def test_a_line_with_nothing_charged_is_not_a_conflict(cents: int) -> None:
    # A credit that reverses nothing is also reported as unmatched.
    expected = NOTHING if cents == 0 else ("partial", [])
    assert judged(pair(chargeCents=cents)) == expected
    lines = pair()
    lines[0].chargeCents = cents
    assert judged(lines) == expected


def test_a_reversed_charge_is_not_a_conflict() -> None:
    assert judged([*pair(), line(3, code="B", chargeCents=-900)]) == NOTHING


@pytest.mark.parametrize("field", ["serviceDate", "code", "chargeCents"])
def test_a_missing_value_is_neither_a_match_nor_a_problem(field: str) -> None:
    assert judged(pair(**{field: None})) == ("partial", [])
    assert judged(pair(), unclear=unread(f"/bill/lines/1/{field}")) == ("partial", [])


def test_an_unread_modifier_matters_only_where_it_could_excuse() -> None:
    unclear = unread("/bill/lines/1/modifiers")
    assert judged(pair(), unclear=unclear) == ("partial", [])
    assert judged(pair(), rule("A", "B", modifierAllowed=False), unclear=unclear) == FOUND
    assert judged(pair(serviceDate="2026-10-15"), unclear=unclear) == NOTHING
    lines = pair()
    lines[0].modifiers = ["M1"]
    assert judged(lines, unclear=unclear) == NOTHING


def test_nothing_to_judge_does_not_run_and_omitted_rows_are_partial() -> None:
    assert judged([]) == ("not_run", [])
    assert judged([line(1, code=None)]) == ("not_run", [])
    assert judged(pair(), unclear=unread("/bill/lines/-"))[0] == "partial"


def with_credit(**changes: object) -> list[BillLine]:
    return [*pair(), line(3, **{"code": "B", "chargeCents": -900, **changes})]


@pytest.mark.parametrize("field", ["units", "code", "modifiers"])
def test_a_charge_that_an_unreadable_credit_may_belong_to_is_not_questioned(field: str) -> None:
    unclear = unread(f"/bill/lines/2/{field}")
    assert judged(with_credit(**{field: None}), unclear=unclear) == ("partial", [])


def test_an_unread_description_does_not_stop_a_reversal() -> None:
    unclear = unread("/bill/lines/2/description")
    assert judged(with_credit(description=None), unclear=unclear) == NOTHING


def test_a_partial_credit_holds_back_the_included_charge() -> None:
    run, findings = check_conflicts(with_credit(chargeCents=-800), [rule("A", "B")], [])
    assert (run.status, findings) == ("partial", [])
    assert run.reason == (
        "Could not match 1 credit on the bill to a charge. "
        "Did not compare 1 charge that a credit on the bill may belong to"
    )


@pytest.mark.parametrize("change", [{"code": "A"}, {"serviceDate": "2026-10-15"}])
def test_a_credit_that_cannot_be_the_included_charge_changes_nothing(
    change: dict[str, object],
) -> None:
    assert judged(with_credit(chargeCents=-1, **change)) == ("partial", FOUND[1])


def test_reasons_name_the_amount_and_tell_missing_from_unread() -> None:
    lines = pair(chargeCents=None)
    absent, _ = check_conflicts(lines, [rule("A", "B")], [])
    unclear = unread("/bill/lines/1/chargeCents")
    unreadable, _ = check_conflicts(lines, [rule("A", "B")], unclear)
    assert absent.reason == "The date, code or amount is missing on 1 line"
    assert unreadable.reason == "Could not read the date, code or amount of 1 line"


def test_a_discount_with_its_own_description_does_not_hide_a_conflict() -> None:
    lines = with_credit(code=None, description="Self-pay discount", chargeCents=-500)
    assert judged(lines) == ("partial", FOUND[1])


def main_credit(**changes: object) -> list[BillLine]:
    """The pair and a credit for the whole of the main charge."""
    return with_credit(**{"code": "A", "chargeCents": -14000, **changes})


@pytest.mark.parametrize("field", ["units", "code", "modifiers", "serviceDate"])
def test_a_main_charge_that_may_be_cancelled_in_full_holds_the_conflict(field: str) -> None:
    lines = main_credit(**{field: None})
    assert judged(lines, unclear=unread(f"/bill/lines/2/{field}")) == ("partial", [])


def test_a_main_charge_is_held_when_a_value_is_absent_or_its_credit_is_split() -> None:
    assert judged(main_credit(units=None)) == ("partial", [])
    halves = [*main_credit(chargeCents=-7000), line(4, code="A", chargeCents=-7000)]
    assert judged(halves) == ("partial", [])


def test_a_credit_too_small_to_cancel_the_main_charge_leaves_the_conflict() -> None:
    assert judged(main_credit(chargeCents=-13999)) == ("partial", FOUND[1])


def test_an_untouched_main_line_keeps_the_conflict_to_itself() -> None:
    lines = [*main_credit(units=2), line(4, code="A", chargeCents=20000)]
    assert judged(lines) == ("partial", [(["bill-4", "bill-2"], 900)])


def test_without_a_main_charge_nothing_is_said_to_be_held_back() -> None:
    lines = [line(2, code="B", chargeCents=900), line(3, code="B", chargeCents=-800)]
    run, findings = check_conflicts(lines, [rule("A", "B")], [])
    assert findings == []
    assert run.reason == "Could not match 1 credit on the bill to a charge"


def test_a_bill_of_only_an_unmatched_credit_is_not_checked() -> None:
    assert judged([line(1, chargeCents=-900)]) == ("not_run", [])


@pytest.mark.parametrize("cents", [900, 14000], ids=["included", "main"])
def test_an_uncoded_credit_for_exactly_one_charge_of_a_pair_holds_the_conflict(
    cents: int,
) -> None:
    lines = with_credit(code=None, description="Reversal of charge", chargeCents=-cents)
    assert judged(lines) == ("partial", [])
