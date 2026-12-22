"""What leaves the process. Every layout here is made for these tests."""

import pytest
from ai_fakes import ITEM, Text, cells, charges, make_pdf, rows
from medbill_ai.pdf import parse
from medbill_ai.table import Prepared, TableText, prepare


def prepared(*pages: list[Text]) -> Prepared:
    return prepare(parse(make_pdf(*pages)))


def sent(*pages: list[Text]) -> str:
    """The text a model would be given for these pages."""
    text = prepared(*pages).text
    return text.numbered() if text else ""


def flat(text: str) -> str:
    return " ".join(text.split())


HEADER = rows(
    "Riverbend Clinic",
    "Seen on behalf of   Jane Q Testperson",
    "Client: Jane Testperson",
    "c/o Jane Testperson",
    "12 Maple Court",
    "Springfield, IL 62704",
    "Yr of birth 1985/March/04 noted",
    "Natal day: 1985/03/04",
    "Cardholder ref XQH-99120034 jane@example.com (555) 010-4477",
)


def test_nothing_above_or_below_the_table_is_sent() -> None:
    footer: list[Text] = [(40, 700, "Questions about Jane Testperson's stay? Write to us.")]
    text = sent(HEADER + charges(ITEM, top=300) + footer)
    assert flat(text.replace("|", "| ")).count("2026-10-14") == 1
    for secret in ("Jane", "Testperson", "Maple", "Springfield", "62704", "1985", "XQH", "4477"):
        assert secret not in text
    assert "Riverbend" not in text
    # Lines keep their numbers.
    assert text.splitlines()[0] == "1|" and len(text.splitlines()) == 12


def test_a_table_line_and_a_total_are_masked_as_a_second_layer() -> None:
    page = [
        *rows("Patient: Jane Testperson", "Member ID: ZK-5521", "DOB: 04/05/2019"),
        *charges(
            ("2026-10-14", "DEMO-301", "Image for Testperson's knee", "1", "$140.00"),
            ("2026-10-14", "DEMO-302", "Ref ZK-5521 born 4/5/2019", "1", "$90.00"),
            top=200,
        ),
        (300, 300, "Balance for Jane"),
        (450, 300, "$230.00"),
        (40, 318, "Amount due from Quentin"),
        (450, 318, "$230.00"),
    ]
    text = sent(page)
    for secret in ("Jane", "Testperson", "5521", "2019", "Quentin"):
        assert secret not in text
    assert "[NAME]" in text and "[ID]" in text and "[DOB]" in text
    assert "Amount due from [NAME]" in flat(text) and "$230.00" in text


@pytest.mark.parametrize(
    "born",
    [
        "1964/07/08",
        "Jul 08, 1964",
        "July 8 1964",
        "08 Jul 1964",
        "8-Jul-64",
        "07-08-64",
        "07.08.1964",
    ],
)
def test_a_birth_date_is_not_sent_in_any_format(born: str) -> None:
    page = rows("Somebody: Jane Testperson", f"Anniversary of arrival: {born}") + charges(ITEM)
    assert "64" not in sent(page).replace("62704", "")


def test_an_amount_that_matches_a_postcode_by_chance_is_kept() -> None:
    page = rows("Jane Testperson", "12 Maple Court", "Springfield, IL 80257")
    assert "$802.57" in sent(page + charges((*ITEM[:4], "$802.57")))


def test_a_header_line_with_a_date_and_an_amount_is_not_a_row() -> None:
    stub: list[Text] = [(40, 60, "Jane Testperson"), (250, 60, "2026-10-20"), (450, 60, "$9.00")]
    assert "Testperson" not in sent(stub + charges(ITEM))


@pytest.mark.parametrize("amount", ["727.96 USD", "less 4.37", "minus USD 12.00"])
def test_a_total_keeps_its_label_when_its_amount_holds_letters(amount: str) -> None:
    page = charges(ITEM) + [(300, 260, "Deducted for the plan"), (450, 260, amount)]
    assert f"Deducted for the plan {amount}" in flat(sent(page))


TWO_CHARGES = charges((*ITEM[:4], "140.00"), (*ITEM[:4], "60.00"))


def block(*totals: tuple[str, str], top: float = 280) -> list[Text]:
    page: list[Text] = []
    for index, (label, amount) in enumerate(totals):
        page += [(300, top + 18 * index, label), (450, top + 18 * index, amount)]
    return page


def test_totals_are_known_by_the_sum_of_the_charges_whatever_they_are_called() -> None:
    page = TWO_CHARGES + block(("Tally", "200.00"), ("Waived", "150.00"), ("Yours", "50.00"))
    result = prepared(page)
    assert result.text and len(result.rows) == 2
    text = flat(result.text.numbered())
    for line in ("Tally 200.00", "Waived 150.00", "Yours 50.00"):
        assert line in text


def test_labelled_amounts_that_do_not_fit_the_sums_are_withheld() -> None:
    text = sent(TWO_CHARGES + block(("Tally", "999.00"), ("Yours", "50.00")))
    assert "Tally" not in text and "Yours" not in text


@pytest.mark.parametrize(
    "stub",
    [
        [(40, 300, "Jane Testperson"), (220, 300, "2026-10-20"), (450, 300, "$200.00")],
        [(40, 270, "Jane Testperson"), (450, 270, "200.00")],
    ],
    ids=["dated, below the totals", "a name and an amount among totals"],
)
def test_a_stub_below_the_table_is_not_sent(stub: list[Text]) -> None:
    page = TWO_CHARGES + block(("Total", "200.00"), top=252) + stub
    assert "Testperson" not in sent(page)


def test_a_dated_line_far_below_the_table_is_not_a_row() -> None:
    stub: list[Text] = [(40, 500, "Jane Testperson"), (220, 500, "2026-10-20"), (450, 500, "$9.00")]
    assert "Testperson" not in sent(TWO_CHARGES + stub)


@pytest.mark.parametrize(
    "between",
    [
        [(40, 227, "Jane Testperson")],
        [(40, 227, "Jane Testperson"), (220, 227, "2026-10-20")],
        [(220, 227, "Testperson household")],
    ],
    ids=["a name", "a name and a date", "a name under the description"],
)
def test_text_between_rows_that_is_not_part_of_the_table_is_withheld(between: list[Text]) -> None:
    page = charges(ITEM) + between + cells(236, *ITEM)
    assert "Testperson" not in sent(page)


def test_an_account_balance_is_a_total_not_a_header() -> None:
    assert "$7.00" in sent(charges(ITEM) + rows("Account balance: $7.00"))


def test_headings_sections_and_dates_are_sent() -> None:
    page = [
        *rows("Riverbend Clinic"),
        *cells(100, "Date", "Code", "Description", "Qty", "Amount"),
        (40, 118, "Radiology"),
        (40, 136, "Oct 14, 2026"),
        *cells(154, "", "DEMO-301", "Chest image", "1", "140.00"),
        (220, 164, "both sides"),
        *cells(182, "", "DEMO-302", "Chest image", "1", "90.00"),
        (40, 200, "Subtotal, Radiology: $230.00"),
    ]
    result = prepared(page)
    assert result.text
    text = flat(result.text.numbered())
    for part in ("Description Qty Amount", "Radiology", "Oct 14, 2026", "both sides"):
        assert part in text
    assert "Riverbend" not in text
    assert len(result.rows) == 2 and result.date_heading(min(result.rows))


@pytest.mark.parametrize(
    "description",
    [
        "Foley catheter 3 way",
        "Blood unit 1",
        "1 unit 250 mg",
        "64 slice CT",
        "Transport of patient",
        "Give 1 per Dr order",
    ],
)
def test_service_descriptions_are_kept(description: str) -> None:
    page = charges(("2026-10-14", "DEMO-301", description, "1", "$140.00"))
    assert description in flat(sent(page))


@pytest.mark.parametrize("day", ["07-13-26", "07-13-2026", "13-07-2026", "2026/07/13"])
def test_masking_keeps_service_dates(day: str) -> None:
    assert day in sent(charges((day, "DEMO-301", "Chest image", "1", "140.00")))


@pytest.mark.parametrize(
    "page",
    [
        rows("10/14/2026 DEMO-301 Chest image 1 140.00"),
        rows("10/14/2026 Chest image 140.00", "10/15/2026 Chest image 140.00"),
        cells(60, "Date", "", "Description", "", "Amount")
        + [(40, 80, "see the attached pages for your charges of $5.00 and more")],
    ],
    ids=["one line with a code", "lines without columns", "heading without rows"],
)
def test_an_unrecognised_table_sends_nothing(page: list[Text]) -> None:
    result = prepared(rows("Patient: Jane Testperson") + page)
    assert result.text is None


def test_table_text_cannot_be_made_by_hand() -> None:
    with pytest.raises(TypeError):
        TableText(parse(make_pdf(rows("Patient: Jane Testperson"))), object())


@pytest.mark.parametrize(
    ("printed", "account"),
    [
        ("Account: QX-5521", "QX-5521"),
        ("Visit number: QX-5521", "QX-5521"),
        ("A/C: QX-5521", "QX-5521"),
        ("Please quote: QX-5521", "QX-5521"),
        ("Invoice no. QX-5521", "QX-5521"),
        ("Case: QX-5521", "QX-5521"),
        ("Case number QX-7730", "QX-7730"),
        ("Account: QX-5521   Account: QX-9999", None),
        ("Ledger QX-5521", None),
    ],
)
def test_the_account_number_is_read_locally_or_not_at_all(
    printed: str, account: str | None
) -> None:
    result = prepared(rows(printed) + charges(ITEM))
    assert result.header.account == account
    assert result.text and "QX" not in result.text.numbered()


@pytest.mark.parametrize(
    ("printed", "day"),
    [
        ("Statement date: 03 May 2026", "2026-05-03"),
        ("Issued: 05-23-26", "2026-05-23"),
        ("Date of issue: 2026-05-03", "2026-05-03"),
        ("Printed: 04.05.2026", None),
        ("Due date: 2026-05-03", None),
    ],
)
def test_the_statement_date_is_read_locally_or_not_at_all(printed: str, day: str | None) -> None:
    found = prepared(rows(printed) + charges(ITEM)).header.statement_date
    assert (found.isoformat() if found else None) == day


def test_organisation_names_are_read_locally() -> None:
    page = rows("Riverbend Family Clinic", "Northern Mutual Benefits") + charges(
        ("2026-10-14", "", "Medical supplies", "1", "$5.00")
    )
    header = prepared(page).header
    assert header.provider == "Riverbend Family Clinic"
    assert header.plan == "Northern Mutual Benefits"
    two = rows("Riverbend Clinic", "Lakeside Clinic") + charges(ITEM)
    assert prepared(two).header.provider is None


def test_a_name_on_a_subtotal_line_without_an_amount_is_masked() -> None:
    page = charges(ITEM) + [(40, 227, "Subtotal for Testperson")] + cells(236, *ITEM)
    text = flat(sent(page))
    assert "Subtotal for [NAME]" in text
