import json

import pytest
from ai_fakes import FakeProvider, Text, make_pdf, rows
from medbill_ai.extract import extract_bill
from medbill_ai.mask import MaskedText, mask
from medbill_ai.pdf import read_pdf


def sent(*pages: list[Text]) -> str:
    """The exact text a model is given for these pages."""
    provider = FakeProvider("{}")
    extract_bill(make_pdf(*pages), provider)
    return provider.sent


@pytest.mark.parametrize(
    ("printed", "secrets"),
    [
        ("Patient: Jane Q Testperson", ["Jane", "Testperson"]),
        ("Patient Name Jane Testperson", ["Jane", "Testperson"]),
        ("Guarantor: Testperson, John", ["John", "Testperson"]),
        ("Name: Jane Testperson", ["Jane", "Testperson"]),
        ("Address: 12 Maple Court, Springfield, IL 62704", ["Maple", "Springfield", "62704"]),
        ("Mailing address: Rural Route Nowhere", ["Rural", "Nowhere"]),
        ("742 Evergreen Terrace Apt 4B", ["Evergreen", "4B"]),
        ("P.O. Box 1234", ["1234"]),
        ("Date of Birth: 03/04/1985", ["03/04/1985"]),
        ("DOB 3/4/2019", ["2019"]),
        ("Born: March 4, 1985", ["March", "1985"]),
        ("seen as 1985-03-04 before", ["1985"]),
        ("Account Number: AB-778-Q", ["AB-778-Q"]),
        ("Acct # 99887", ["99887"]),
        ("Member ID: XQH1234", ["XQH1234"]),
        ("Group No. G-55", ["G-55"]),
        ("MRN: 40017", ["40017"]),
        ("SSN 123-45-6789", ["123-45-6789"]),
        ("reference ZZ99120034 attached", ["99120034"]),
        ("Call (555) 010-4477 or jane@example.com", ["010-4477", "jane@"]),
        ("Prepared for Mrs. Jane Testperson", ["Jane", "Testperson"]),
        ("Dear Jane Testperson,", ["Jane", "Testperson"]),
        ("Name: Jane Testperson", ["Testperson"]),
        ("Patient: Jane Testperson DOB: 03/04/1985", ["Jane", "Testperson", "1985"]),
    ],
)
def test_personal_details_are_masked(printed: str, secrets: list[str]) -> None:
    text = sent(rows(printed))
    for secret in secrets:
        assert secret not in text


@pytest.mark.parametrize(
    "printed",
    [
        "2026-10-14 18:20 DEMO-102 Emergency visit 1 $1,170.00",
        "Patient responsibility $652.00",
        "Total charges 123456.00",
        "Provider: Example Valley Hospital",
        "Statement date: 2026-11-05",
        "Plan name: Gold",
        "64 slice CT",
    ],
)
def test_billing_text_is_kept(printed: str) -> None:
    assert " ".join(sent(rows(printed)).split()) == f"1| {printed}"


@pytest.mark.parametrize(
    "page",
    [
        rows("Patient name:", "Jane Testperson"),
        rows("Patient", "Jane Testperson"),
        [(40, 60, "Patient:"), (300, 60, "Jane Testperson")],
        [(40, 60, "Patient name"), (300, 60, "Statement date: 2026-11-05"),
         (40, 74, "Jane Testperson")],
        [(40, 60, "Patient Name"), (220, 60, "Date of Birth"), (400, 60, "Account Number"),
         (40, 74, "Jane Testperson"), (220, 74, "03/04/1985"), (400, 74, "77120")],
        rows("Jane Testperson", "12 Maple Court", "Springfield, IL 62704"),
    ],
    ids=["colon below", "bare below", "far right", "beside a field", "table header", "mailing"],
)  # fmt: skip
def test_values_away_from_their_label_are_masked(page: list[Text]) -> None:
    text = sent(page)
    for secret in ("Jane", "Testperson", "Maple", "1985", "77120"):
        assert secret not in text


def test_a_value_is_found_below_past_another_column() -> None:
    page: list[Text] = [(40, 60, "Patient name:"), (400, 68, "Page 1"), (40, 76, "Jane Testperson")]
    assert "Testperson" not in sent(page)


def test_a_description_ending_in_a_label_word_hides_nothing_else() -> None:
    printed = ("Transport of patient", "Blood count panel")
    text = sent(rows(*printed))
    assert all(line in " ".join(text.split()) for line in printed)


def test_a_masked_name_is_masked_everywhere_on_every_page() -> None:
    text = sent(rows("Patient: Jane Testperson"), rows("Statement for TESTPERSON, Jane"))
    assert "jane" not in text.lower() and "testperson" not in text.lower()


def test_the_account_number_reaches_the_output_but_not_the_model() -> None:
    pdf = make_pdf(rows("Account: QX-5521", "Ref QX-5521", "2026-10-20 $5.00"))
    data = {
        "accountNumber": {"value": "[ACCOUNT_1]", "cites": [1]},
        "statementDate": {"value": "2026-10-20", "cites": [3]},
        "lines": [],
        "totals": {
            "charges": {"value": "$5.00", "cites": [3]},
            "patientDue": {"value": "$5.00", "cites": [3]},
        },
    }
    provider = FakeProvider(json.dumps(data))
    result = extract_bill(pdf, provider)
    assert "5521" not in provider.sent
    assert result.bill and result.bill.accountNumber == "QX-5521"


@pytest.mark.parametrize("token", ["[ACCOUNT_9]", "[NAME]", "QX-5521"])
def test_a_wrong_placeholder_is_not_restored(token: str) -> None:
    data = {"accountNumber": {"value": token, "cites": [1]}, "lines": [], "totals": {}}
    result = extract_bill(make_pdf(rows("Account: QX-5521")), FakeProvider(json.dumps(data)))
    assert "/bill/accountNumber" in {field.path for field in result.unclear}


def test_masked_text_cannot_be_made_by_hand() -> None:
    lines = read_pdf(make_pdf(rows("Patient: Jane Testperson")))
    with pytest.raises(TypeError):
        MaskedText(lines, {}, object())
    assert "Testperson" not in mask(lines).numbered()
