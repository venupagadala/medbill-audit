import pytest
from medbill_ai import grounding
from medbill_ai.values import dates, times


@pytest.mark.parametrize(
    "printed",
    [
        "05-23-2026",
        "05/23/26",
        "2026/05/23",
        "23.05.2026",
        "May 23 2026",
        "MAY 23, 2026",
        "23 May 2026",
        "23/May/2026",
        "23-May-26",
    ],
)
def test_dates_are_read_as_bills_print_them(printed: str) -> None:
    assert grounding.day(printed, f"row {printed} 1").isoformat() == "2026-05-23"  # type: ignore[union-attr]


def test_september_may_be_abbreviated_with_four_letters() -> None:
    assert [d.isoformat() for d in dates("Sept. 5, 2026")] == ["2026-09-05"]


def test_an_ambiguous_date_is_not_guessed() -> None:
    assert grounding.day("2026-04-05", "05.04.2026") is None
    assert grounding.day("2026-04-05", "04/05/2026", month_first=False) is None


def test_four_digit_times_are_read_but_years_are_not() -> None:
    assert times("May 23 2026 0605 DEMO-2030 $1,930.00") == ["06:05"]


@pytest.mark.parametrize(
    "printed",
    ["USD 209.72", "209.72 USD", "209.72", "$209.72"],
)
def test_amounts_are_accepted_as_copied(printed: str) -> None:
    assert grounding.money(printed, f"row {printed}") == 20972


@pytest.mark.parametrize("printed", ["284.07 CR", "less 284.07", "284.07-", "(284.07)"])
def test_credits_are_negative(printed: str) -> None:
    assert grounding.money(printed, f"row {printed}") == -28407
    assert grounding.money("284.07", f"row {printed}") is None
    assert grounding.money("284.07", f"row {printed}", signed=False) == 28407
