import pytest
from medbill_ai.values import MONEY, cents_of, dates, times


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
    assert [d.isoformat() for d in dates(f"row {printed} 1")] == ["2026-05-23"]


def test_september_may_be_abbreviated_with_four_letters() -> None:
    assert [d.isoformat() for d in dates("Sept. 5, 2026")] == ["2026-09-05"]


def test_an_ambiguous_date_is_not_guessed() -> None:
    assert list(dates("05.04.2026")) == []
    assert list(dates("04/05/2026", month_first=False)) == []


def test_four_digit_times_are_read_but_years_are_not() -> None:
    assert times("May 23 2026 0605 DEMO-2030 $1,930.00") == ["06:05"]


def cents(printed: str) -> int | None:
    found = MONEY.fullmatch(printed)
    return cents_of(found) if found else None


@pytest.mark.parametrize("printed", ["USD 209.72", "209.72 USD", "209.72", "$209.72"])
def test_amounts_are_accepted_as_copied(printed: str) -> None:
    assert cents(printed) == 20972


@pytest.mark.parametrize("printed", ["284.07 CR", "less 284.07", "284.07-", "(284.07)"])
def test_credits_are_negative(printed: str) -> None:
    assert cents(printed) == -28407
