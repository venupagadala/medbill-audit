"""What is kept from a document. Every layout here is made for these tests."""

import pytest
from ai_fakes import ITEM, Text, cells, charges, make_pdf, rows
from medbill_ai.columns import TableText
from medbill_ai.extract import extract_bill
from medbill_ai.pdf import parse
from medbill_ai.table import Prepared, prepare


def prepared(*pages: list[Text]) -> Prepared:
    return prepare(parse(make_pdf(*pages)))


PERSON = rows(
    "Patient: Zelda Quorn",
    "Member ID: ZK-5521-9",
    "DOB: 2019-04-05",
    "14 Maple Court",
    "Springfield, IL 62704",
)


@pytest.mark.parametrize(
    "identity",
    [
        "Zelda",
        "QUORN",
        "14 Maple Court",
        "born 4/5/2019",
        "Apr 05 2019",
        "(555) 010-4477",
        "zq@example.com",
        "123-45-6789",
        "ZK-5521-9",
        "ref 84470021",
    ],
)
def test_a_description_that_holds_an_identity_is_left_out(identity: str) -> None:
    page = charges(("2026-10-14", "DEMO-301", f"Visit {identity}", "1", "$140.00"), top=250)
    result = extract_bill(make_pdf(PERSON + page))
    assert result.bill and result.bill.lines[0].description is None
    assert "/bill/lines/0/description" in {field.path for field in result.unclear}
    assert identity not in result.bill.model_dump_json()


@pytest.mark.parametrize(
    "name",
    ["Zelda Quorn Health Plan", "Quorn Family Clinic", "Clinic (555) 010-4477"],
)
def test_an_organisation_name_that_holds_an_identity_is_left_out(name: str) -> None:
    page = PERSON + rows(*[""] * 6, f"Provider: {name}") + charges(ITEM, top=300)
    assert prepared(page).header.provider is None


def test_a_mailing_block_in_capitals_without_commas_is_known() -> None:
    block = rows("ALDA QUORN", "C/O BRAM QUORN", "12 MAPLE LOOP", "SPRINGFIELD IL 62704")
    page = block + charges(("2026-10-14", "DEMO-301", "Visit of QUORN", "1", "$140.00"))
    result = extract_bill(make_pdf(page))
    assert result.bill and result.bill.lines[0].description is None


def test_an_amount_that_matches_a_postcode_by_chance_is_kept() -> None:
    page = rows("Jane Testperson", "12 Maple Court", "Springfield, IL 80257")
    result = extract_bill(make_pdf(page + charges((*ITEM[:4], "$802.57"))))
    assert result.bill and result.bill.lines[0].chargeCents == 80257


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
    result = extract_bill(make_pdf(page))
    assert result.bill and result.bill.lines[0].description == description


@pytest.mark.parametrize("day", ["07-13-26", "07-13-2026", "13-07-2026", "2026/07/13"])
def test_masking_keeps_service_dates(day: str) -> None:
    result = extract_bill(make_pdf(charges((day, "DEMO-301", "Chest image", "1", "140.00"))))
    assert result.bill and str(result.bill.lines[0].serviceDate) == "2026-07-13"


def test_a_header_line_with_a_date_and_an_amount_is_not_a_row() -> None:
    stub: list[Text] = [(40, 60, "Jane Testperson"), (250, 60, "2026-10-20"), (450, 60, "$9.00")]
    assert len(prepared(stub + charges(ITEM)).charges) == 1


def test_a_header_with_a_balance_on_a_later_page_is_not_a_row() -> None:
    second: list[Text] = [(40, 60, "Alda Quorn"), (220, 60, "2026-10-20"), (450, 60, "$140.00")]
    result = prepared(charges(ITEM), second)
    assert len(result.charges) == 1 and result.unread


@pytest.mark.parametrize(
    "title",
    ["Account Holder", "Customer Name", "Statement For", "Name of Patient", "Employee", "Resident"],
)
def test_a_summary_box_or_coupon_is_not_a_table(title: str) -> None:
    at = (40, 180, 320, 450)
    titles = (title, "Account Number", "Statement Date", "Amount Due")
    values = ("Alda Quorn", "QX-5521", "2026-10-20", "$140.00")
    box: list[Text] = []
    for y in (60, 500):
        box += [(x, y, text) for x, text in zip(at, titles, strict=True)]
        box += [(x, y + 18, text) for x, text in zip(at, values, strict=True)]
    assert len(prepared(box + charges(ITEM)).charges) == 1


def test_a_payments_list_after_the_charges_is_not_read() -> None:
    at = (40, 130, 450)
    paid: list[Text] = [(40, 290, "Payments received")]
    for y, values in (
        (308, ("Date", "Description", "Amount")),
        (326, ("2026-10-20", "Cash", "$40.00")),
    ):
        paid += [(x, y, text) for x, text in zip(at, values, strict=True)]
    total: list[Text] = [(300, 250, "Total charges"), (450, 250, "$140.00")]
    assert len(prepared(charges(ITEM) + total + paid).charges) == 1
    assert len(prepared(charges(ITEM) + paid).charges) == 1


def test_a_box_with_no_date_code_or_units_is_not_a_table() -> None:
    at = (40.0, 250.0, 450.0)
    page: list[Text] = [(x, 200, t) for x, t in zip(at, ("Item", "Amount", "You owe"), strict=True)]
    page += [(40, 218, "2026-10-14")]
    page += [(x, 236, t) for x, t in zip(at, ("Alda Quorn", "$140.00", "$40.00"), strict=True)]
    assert not prepared(page).readable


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
def test_an_unrecognised_table_is_not_readable(page: list[Text]) -> None:
    assert not prepared(rows("Patient: Jane Testperson") + page).readable


def test_table_text_cannot_be_made_by_hand() -> None:
    with pytest.raises(TypeError):
        TableText("Patient: Jane Testperson", object())


@pytest.mark.parametrize(
    ("printed", "account"),
    [
        ("Account: QX-5521", "QX-5521"),
        ("Visit number: QX-5521", "QX-5521"),
        ("A/C: QX-5521", "QX-5521"),
        ("Please quote: QX-5521", "QX-5521"),
        ("Invoice no. QX-5521", None),
        ("Statement number: QX-5521", None),
        ("Account: see reverse   Reference: QX-7730", None),
        ("Account: QX-5521   Account: QX-9999", None),
        ("Ledger QX-5521", None),
    ],
)
def test_the_account_number_is_read_or_not_at_all(printed: str, account: str | None) -> None:
    assert prepared(rows(printed) + charges(ITEM)).header.account == account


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
def test_the_statement_date_is_read_or_not_at_all(printed: str, day: str | None) -> None:
    found = prepared(rows(printed) + charges(ITEM)).header.statement_date
    assert (found.isoformat() if found else None) == day


def test_organisation_names_are_read() -> None:
    page = rows("Riverbend Family Clinic", "Northern Mutual Benefits") + charges(
        ("2026-10-14", "", "Medical supplies", "1", "$5.00")
    )
    header = prepared(page).header
    assert header.provider == "Riverbend Family Clinic"
    assert header.plan == "Northern Mutual Benefits"
    two = rows("Riverbend Clinic", "Lakeside Clinic") + charges(ITEM)
    assert prepared(two).header.provider is None


@pytest.mark.parametrize(
    "header",
    [
        rows("Riverbend Physicians", "Example Health Plan"),
        rows("Riverbend Physicians", "Medical Records Department"),
    ],
)
def test_a_plan_or_a_department_is_not_the_provider(header: list[Text]) -> None:
    assert prepared(header + charges(ITEM)).header.provider is None


def test_a_street_word_alone_does_not_hide_an_organisation() -> None:
    page = rows("Jane Testperson", "12 Sample Court", "Springfield, IL 62704")
    page += rows(*[""] * 5, "Sample Ridge Medical Center")
    assert prepared(page + charges(ITEM)).header.provider == "Sample Ridge Medical Center"


@pytest.mark.parametrize(
    "printed",
    [
        "Member reference: QX-5521",
        "Patient reference number: QX-5521",
        "Subscriber reference no. QX-5521",
        "Member account: QX-5521",
        "Group reference: QX-5521",
        "Account: 123-45-6789",
    ],
)
def test_a_number_of_the_person_is_no_account(printed: str) -> None:
    assert prepared(rows(printed) + charges(ITEM, top=300)).header.account is None


def test_a_number_printed_as_a_member_id_is_no_account() -> None:
    page = rows("Member ID: QX-5521", "Account: QX-5521")
    assert prepared(page + charges(ITEM, top=300)).header.account is None


@pytest.mark.parametrize(
    "page",
    [
        rows("Care Center Resident Alda Quorn"),
        rows("Alda Quorn Health Plan Member"),
        rows("Plan:", "Alda Quorn"),
        rows("Provider:", "Alda Quorn"),
    ],
    ids=["resident", "plan member", "empty plan label", "empty provider label"],
)
def test_a_persons_name_is_not_a_provider_or_a_plan(page: list[Text]) -> None:
    header = prepared(page + charges(ITEM, top=300)).header
    assert header.provider is None and header.plan is None


def test_a_service_or_a_heading_is_not_a_provider_or_a_plan() -> None:
    page = charges(("2026-10-14", "DEMO-301", "Home Health Visit", "1", "$5.00"))
    page += cells(300, "Date", "Code", "Description", "Qty", "Plan Paid")
    header = prepared(page).header
    assert header.provider is None and header.plan is None


def test_a_column_of_who_care_was_for_is_not_a_description() -> None:
    at = (40.0, 130.0, 300.0, 450.0)
    page: list[Text] = []
    for y, values in (
        (200, ("Date", "Code", "Care for", "Amount")),
        (218, ("2026-10-14", "DEMO-301", "Alda", "$5.00")),
    ):
        page += [(x, y, v) for x, v in zip(at, values, strict=True)]
    result = extract_bill(make_pdf(page))
    assert result.bill and result.bill.lines[0].description is None
