"""Pages built to get something past the table model, and values taken from the wrong cell."""

import io
import json
import random
import string
from typing import Any

import pytest
from ai_fakes import ITEM, FakeProvider, Text, charges, make_pdf, rows
from medbill_ai.duplicate import check_duplicates
from medbill_ai.extract import BillExtraction, extract_bill
from medbill_ai.pdf import parse
from medbill_ai.table import Prepared, prepare
from reportlab.pdfgen.canvas import Canvas

NAMES = ("Alda Quorn", "Bram Quorn", "Cleo Quorn")


def prepared(*pages: list[Text]) -> Prepared:
    return prepare(parse(make_pdf(*pages)))


def sent(*pages: list[Text]) -> str:
    text = prepared(*pages).text
    return text.numbered() if text else ""


def line(y: float, *values: str, at: tuple[float, ...]) -> list[Text]:
    return [(x, y, value) for x, value in zip(at, values, strict=True) if value]


@pytest.mark.parametrize(
    "title",
    ["Patient", "Patient Name", "Member", "Family member", "For", "Seen", "DOB", "Member no", ""],
)
def test_a_column_that_is_not_about_billing_is_not_sent(title: str) -> None:
    at = (40, 130, 280, 450)
    page = line(200, "Date", title, "Description", "Amount", at=at)
    for index, name in enumerate(NAMES):
        page += line(218 + 18 * index, "2026-10-14", name, "Chest image", "$140.00", at=at)
    result = prepared(page)
    assert result.text and len(result.rows) == 3
    text = result.text.numbered()
    assert "Quorn" not in text and "Chest image" in text
    for name in NAMES:
        assert name.split()[0] not in text


def test_a_heading_that_mixes_a_name_with_services_is_not_a_table() -> None:
    at = (40, 130, 450)
    page = line(200, "Date", "Patient / Service", "Amount", at=at)
    page += line(218, "2026-10-14", "Alda Quorn", "$140.00", at=at)
    assert prepared(page).text is None


@pytest.mark.parametrize(
    "title",
    ["Account Holder", "Customer Name", "Statement For", "Name of Patient", "Employee", "Resident"],
)
def test_a_summary_box_or_coupon_is_not_a_table(title: str) -> None:
    at = (40, 180, 320, 450)
    box: list[Text] = line(60, title, "Account Number", "Statement Date", "Amount Due", at=at)
    box += line(78, "Alda Quorn", "QX-5521", "2026-10-20", "$140.00", at=at)
    coupon: list[Text] = line(500, title, "Account Number", "Statement Date", "Amount Due", at=at)
    coupon += line(518, "Alda Quorn", "QX-5521", "2026-10-20", "$140.00", at=at)
    assert "Quorn" not in sent(box + charges(ITEM) + coupon)


def test_a_header_with_a_balance_on_a_later_page_is_not_a_row() -> None:
    second: list[Text] = [(40, 60, "Alda Quorn"), (220, 60, "2026-10-20"), (450, 60, "$140.00")]
    result = prepared(charges(ITEM), second)
    assert result.text and "Quorn" not in result.text.numbered()
    assert len(result.rows) == 1 and result.unread


@pytest.mark.parametrize(
    "label",
    [
        "TOTAL FOR ALDA QUORN",
        "BALANCE DUE FROM ALDA QUORN",
        "Subtotal ALDA QUORN",
        "Quorn total",
        "Alda Quorn balance",
    ],
)
def test_no_total_or_its_label_is_sent(label: str) -> None:
    page = charges(ITEM) + [(220, 250, label), (450, 250, "$140.00")]
    page += [(220, 268, "Balance due"), (450, 268, "$99.00")]
    result = prepared(page)
    assert result.text
    text = result.text.numbered()
    assert "QUORN" not in text.upper() and "99.00" not in text
    assert result.totals["patientDue"].value == "$99.00"


def test_a_payments_list_after_the_charges_is_not_sent() -> None:
    at = (40, 130, 450)
    paid = [(40, 290, "Payments received")] + line(308, "Date", "Description", "Amount", at=at)
    paid += line(326, "2026-10-20", "Alda Quorn", "$40.00", at=at)
    total = [(300, 250, "Total charges"), (450, 250, "$140.00")]
    assert "Quorn" not in sent(charges(ITEM) + total + paid)


def test_a_two_column_list_is_reported_as_not_recognised() -> None:
    at = (40, 450)
    page = line(200, "Service", "Charge", at=at)
    page += line(218, "Chest image", "140.00", at=at) + line(236, "Chest image", "140.00", at=at)
    provider = FakeProvider("{}")
    result = extract_bill(make_pdf(page), provider)
    assert result.itemized and result.bill is None and provider.sent == ""
    assert [field.path for field in result.unclear] == ["/bill"]


def test_a_mailing_block_in_capitals_without_commas_is_masked_in_a_description() -> None:
    block = rows("ALDA QUORN", "C/O BRAM QUORN", "12 MAPLE LOOP", "SPRINGFIELD IL 62704")
    page = block + charges(("2026-10-14", "DEMO-301", "Visit of QUORN", "1", "$140.00"))
    assert "QUORN" not in sent(page)


def test_a_total_under_the_description_column_is_not_a_row() -> None:
    at = (40.0, 130.0, 380.0, 450.0)
    page = line(200, "Code", "Description", "Qty", "Amount", at=at)
    page += [(40, 218, "10/14/2026")]
    page += line(236, "DEMO-301", "Chest image", "1", "$140.00", at=at)
    page += line(254, "", "TOTAL FOR ALDA QUORN", "", "$140.00", at=at)
    page += line(272, "", "Alda Quorn balance", "", "$140.00", at=at)
    result = prepared(page)
    assert result.text and result.rows == {3}
    assert "QUORN" not in result.text.numbered().upper()


@pytest.mark.parametrize(("shade", "sent_"), [(0.97, False), (0.5, True)])
def test_text_too_light_to_see_is_not_read(shade: float, sent_: bool) -> None:
    buffer = io.BytesIO()
    canvas = Canvas(buffer)
    canvas.drawString(40, 700, "visible")
    canvas.setFillGray(shade)
    canvas.drawString(40, 680, "faint")
    canvas.save()
    assert ("faint" in " ".join(row.text for row in parse(buffer.getvalue()))) is sent_


# Values must come from the row's own cell in the matching column.


def item(number: int, **values: Any) -> dict[str, Any]:
    wanted = {
        "serviceDate": "2026-10-14",
        "code": "DEMO-301",
        "description": "Chest image",
        "units": "1",
        "charge": "$140.00",
    }
    return {"cites": [number], **wanted, **values}


def extract(page: list[Text], *items: dict[str, Any]) -> BillExtraction:
    return extract_bill(make_pdf(page), FakeProvider(json.dumps({"lines": list(items)})))


def unclear(result: BillExtraction) -> set[str]:
    return {
        field.path.removeprefix("/bill/lines/") for field in result.unclear if "lines" in field.path
    }


def status(result: BillExtraction) -> str:
    assert result.bill
    return str(check_duplicates(result.bill.lines, result.unclear)[0].status)


TIMED = (40.0, 130.0, 220.0, 330.0, 380.0, 450.0)


def timed(*extra: list[Text]) -> list[Text]:
    page = line(200, "Date", "Code", "Description", "Time", "Qty", "Amount", at=TIMED)
    for more in extra:
        page += more
    return page


def stacked(y: float, time: str) -> list[Text]:
    first = line(y, "2026-10-14", "", "Chest image", "", "1", "$140.00", at=TIMED)
    return first + line(y + 12, "", "DEMO-301", "", time, "", "", at=TIMED)


def test_a_row_cannot_take_a_value_from_the_lines_of_another() -> None:
    page = timed(stacked(218, "08:15"), stacked(248, "20:30"))
    result = extract(
        page,
        item(2, cites=[2, 3], serviceTime="08:15"),
        item(4, cites=[3, 4], serviceTime="08:15"),
    )
    assert result.bill
    assert [row.serviceTime for row in result.bill.lines] == ["08:15", None]
    assert unclear(result) == {"1/serviceTime"}
    assert status(result) == "partial"


def test_a_continuation_line_that_is_withheld_makes_its_values_unclear() -> None:
    first = line(218, "2026-10-14", "", "Chest image", "", "1", "$140.00", at=TIMED)
    second = line(248, "2026-10-14", "", "Chest image", "", "1", "$140.00", at=TIMED)
    page = timed(
        first,
        [(220, 230, "Code DEMO-301 Mod M1 at 08:15")],
        second,
        [(220, 260, "Code DEMO-301 Mod M2 at 20:30")],
    )
    result = extract(page, item(2, code=""), item(4, code=""))
    assert {"0/code", "0/modifiers", "0/serviceTime", "1/modifiers"} <= unclear(result)
    assert status(result) == "not_run"


def test_a_two_digit_modifier_left_out_is_unclear() -> None:
    page = charges(("2026-10-14", "DEMO-301 59", "Chest image", "1", "$140.00"), ITEM)
    result = extract(page, item(2), item(3))
    assert unclear(result) == {"0/modifiers"}
    assert status(result) == "partial"


@pytest.mark.parametrize(
    ("field", "value", "name"),
    [("description", "Visit level", "description"), ("units", "3", "units")],
)
def test_a_value_is_the_whole_cell_of_its_own_column(field: str, value: str, name: str) -> None:
    page = charges(("2026-10-14", "DEMO-301", "Visit level 3", "1", "$140.00"))
    result = extract(page, item(2, description="Visit level 3") | {field: value})
    assert unclear(result) == {f"0/{name}"}


def test_a_date_heading_that_is_not_understood_ends_the_one_above() -> None:
    at = (40, 130, 220, 380, 450)
    page = line(200, "Date", "Code", "Description", "Qty", "Amount", at=at)
    page += [(40, 218, "10/13/2026")]
    page += line(236, "", "DEMO-301", "Chest image", "1", "$140.00", at=at)
    page += [(40, 254, "10/14/2026 continued")]
    page += line(272, "", "DEMO-301", "Chest image", "1", "$140.00", at=at)
    result = extract(
        page,
        item(3, serviceDate="2026-10-13"),
        item(5, serviceDate="2026-10-13", cites=[2, 5]),
    )
    assert result.bill
    assert [bool(row.serviceDate) for row in result.bill.lines] == [True, False]
    assert status(result) == "partial"


def test_a_service_with_a_total_word_in_it_is_a_row() -> None:
    names = ("Chest image", "Adjustable brace", "Blood panel", "Blood panel")
    page = charges(*[("2026-10-14", "", name, "1", "$140.00") for name in names])
    assert prepared(page).rows == {2, 3, 4, 5}


def test_a_line_with_an_amount_that_is_not_read_makes_the_check_partial() -> None:
    page = charges(ITEM, ITEM) + [(220, 254, "Adjustable brace"), (450, 254, "$35.00")]
    result = extract(page, item(2), item(3))
    assert "-" in unclear(result)
    assert status(result) == "partial"


@pytest.mark.parametrize(
    "header",
    [
        rows("Riverbend Physicians", "Example Health Plan"),
        rows("Riverbend Physicians", "Medical Records Department"),
    ],
)
def test_a_plan_or_a_department_is_not_the_provider(header: list[Text]) -> None:
    assert prepared(header + charges(ITEM)).header.provider is None


def test_a_payments_list_before_any_total_is_not_read_as_charges() -> None:
    at = (40.0, 130.0, 450.0)
    paid = [(40, 290, "Payments received")] + line(308, "Date", "Description", "Amount", at=at)
    paid += line(326, "2026-10-20", "Alda Quorn", "$40.00", at=at)
    assert "Quorn" not in sent(charges(ITEM) + paid)


def test_a_box_with_no_date_code_or_units_is_not_a_table() -> None:
    at = (40.0, 250.0, 450.0)
    page = line(200, "Item", "Amount", "You owe", at=at)
    page += [(40, 218, "2026-10-14")]
    page += line(236, "Alda Quorn", "$140.00", "$40.00", at=at)
    assert prepared(page).text is None


def pdf_with_a_font_that_maps_g_to(code: str) -> bytes:
    """A charge row whose "g" the font's own table turns into another character."""
    cmap = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
        "/CMapName /T def 1 begincodespacerange <00> <FF> endcodespacerange "
        "1 beginbfrange <20> <7E> <0020> endbfrange "
        f"1 beginbfchar <67> <{code}> endbfchar endcmap end end"
    )
    values = ((40, "Date"), (130, "Code"), (220, "Description"), (380, "Qty"), (450, "Amount"))
    charge = ((40, "2026-10-14"), (130, "DEMO-301"), (220, "Chest image"), (380, "1"))
    content = "".join(
        f"BT /F 9 Tf {x} {y} Td ({text}) Tj ET "
        for y, texts in ((600, values), (582, (*charge, (450, "$140.00"))))
        for x, text in texts
    )
    objects = [
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        "/Resources<</Font<</F 5 0 R>>>>>>",
        f"<</Length {len(content)}>>stream\n{content}\nendstream",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/ToUnicode 6 0 R>>",
        f"<</Length {len(cmap)}>>stream\n{cmap}\nendstream",
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    start = len(out)
    out += f"xref\n0 7\n0000000000 65535 f \n{table}"
    out += f"trailer<</Size 7/Root 1 0 R>>\nstartxref\n{start}\n%%EOF"
    return out.encode("latin-1")


@pytest.mark.parametrize("code", ["0000", "0007", "009F"])
def test_a_control_character_from_a_font_reaches_nothing(code: str) -> None:
    data = pdf_with_a_font_that_maps_g_to(code)
    reply = json.dumps({"lines": [item(2, description="Chest ima" + chr(int(code, 16)) + "e")]})
    provider = FakeProvider(reply)
    result = extract_bill(data, provider)
    assert result.bill and result.bill.lines[0].description is None
    assert "0/description" in unclear(result)
    returned = result.bill.model_dump_json() + json.dumps(
        [field.model_dump() for field in result.unclear]
    )
    for text in (returned, provider.sent):
        assert all(c.isprintable() or c == "\n" for c in text)
    assert "ima" not in provider.sent and "DEMO-301" in provider.sent


@pytest.mark.parametrize("modifiers", [[""] * 30_000, ["M1"] * 5])
def test_a_long_list_of_modifiers_leaves_one_unclear_field(modifiers: list[str]) -> None:
    result = extract(charges(ITEM), item(2, modifiers=modifiers))
    assert unclear(result) == {"0/modifiers"}


def test_more_modifiers_than_a_charge_has_are_not_accepted() -> None:
    five = ["M1", "M2", "M3", "M4", "M5"]
    at = (40.0, 130.0, 300.0, 420.0, 480.0)
    page = line(200, "Date", "Code", "Description", "Qty", "Amount", at=at)
    values = ("2026-10-14", "DEMO-301 " + " ".join(five), "Chest image", "1", "$140.00")
    page += line(218, *values, at=at)
    result = extract(page, item(2, modifiers=five))
    assert result.bill and result.bill.lines[0].modifiers is None
    assert unclear(result) == {"0/modifiers"}


def test_a_document_that_is_mostly_unclear_is_refused_with_one_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("medbill_ai.extract.MAX_UNCLEAR", 3)
    result = extract(charges(ITEM, ITEM, ITEM, ITEM))
    assert result.bill is None
    assert [field.path for field in result.unclear] == ["/bill"]


# The guarantee: whatever is not a recognised cell is never sent.

COLUMN_TITLES = {
    "date": ("Date", "DOS", "Service date"),
    "time": ("Time", "At"),
    "code": ("Code", "CPT", "Ref"),
    "modifier": ("Mod", "Modifier"),
    "description": ("Description", "Service", "Item"),
    "units": ("Qty", "Units"),
    "billed": ("Amount", "Charges", "Price"),
}
VALUES = {
    "date": "2026-10-14",
    "time": "08:15",
    "code": "DEMO-301",
    "modifier": "M1",
    "description": "Chest image",
    "units": "1",
    "billed": "$140.00",
}
OTHER_TITLES = ("Patient", "Member", "Family member", "For", "Notes", "Provider", "")


class Markers:
    """Words that stand for private text, each different."""

    def __init__(self, chance: random.Random) -> None:
        self.chance = chance
        self.used: list[str] = []

    def __call__(self) -> str:
        word = "Zq" + "".join(self.chance.choices(string.ascii_lowercase, k=4))
        self.used.append(word)
        return self.chance.choice((word, word.upper()))


def shape(seed: int) -> tuple[list[list[Text]], Markers, int]:
    chance = random.Random(seed)  # noqa: S311
    mark = Markers(chance)
    optional = ["date", "time", "code", "modifier", "units"]
    kinds = chance.sample(optional, chance.randint(1, 3))
    if not {"date", "code", "units"} & set(kinds):
        kinds.append("date")
    kinds += ["description", "billed"]
    kinds += ["other"] * chance.randint(1, min(2, 7 - len(kinds)) if len(kinds) < 7 else 1)
    chance.shuffle(kinds)
    width = 540 // len(kinds)
    at = [36.0 + width * index for index in range(len(kinds))]

    def table_line(y: float, values: list[str]) -> list[Text]:
        return [(x, y, value) for x, value in zip(at, values, strict=True) if value]

    def loose(y: float) -> list[Text]:
        """A line that is no charge: markers alone, under columns or between them."""
        x = chance.choice(at) + chance.choice((0.0, 25.0, 40.0))
        lines: tuple[list[Text], ...] = (
            [(x, y, mark())],
            [(x, y, f"{mark()} {mark()}")],
            [(36, y, f"{mark()} 2026-10-14")],
            [(x, y, f"10/14/2026 {mark()}")],
            [(36, y, f"{mark()}: {mark()}")],
            [(36, y, f"Subtotal {mark()}: $1.00")],
        )
        return chance.choice(lines)

    titles = [
        chance.choice(OTHER_TITLES) if kind == "other" else chance.choice(COLUMN_TITLES[kind])
        for kind in kinds
    ]
    page: list[Text] = [(36, 40, f"{mark()} {mark()}"), (36, 58, f"Patient: {mark()}")]
    page += [(36, 76, f"{mark()} 2026-10-20 $9.00")]
    page += table_line(100, titles)
    y = 118.0
    count = chance.randint(2, 6)
    for _ in range(count):
        values = [mark() if kind == "other" else VALUES[kind] for kind in kinds]
        page += table_line(y, values)
        y += 18
        if chance.random() < 0.6:
            page += loose(y)
            y += 18
        if chance.random() < 0.4:
            # Text in a column that holds something else, on a line under the row.
            index = chance.choice([i for i, kind in enumerate(kinds) if kind != "description"])
            page += [(at[index], y, mark())]
            y += 18
    page += [(36, y, f"TOTAL FOR {mark()}"), (at[-1], y, "$1.00")]
    page += [(36, y + 18, f"{mark()} total $1.00"), (36, y + 36, f"Total charges {mark()} $1.00")]
    page += [(36, y + 54, "Balance due"), (at[-1], y + 54, "$2.00")]
    page += table_line(y + 90, [mark() if kind != "billed" else "$3.00" for kind in kinds])
    page += [(36, y + 200, f"{mark()} {mark()}"), (36, y + 218, f"{mark()} 2026-10-14 $3.00")]
    second: list[Text] = [(36, 40, f"{mark()} 2026-10-20 $9.00"), (36, 58, mark())]
    return [page, second], mark, count


def test_nothing_outside_a_recognised_cell_is_ever_sent() -> None:
    total = 0
    for seed in range(150):
        pages, mark, count = shape(seed)
        result = prepared(*pages)
        assert result.text and len(result.rows) == count, seed
        text = result.text.numbered().upper()
        assert "CHEST IMAGE" in text, seed
        leaked = [word for word in mark.used if word.upper() in text]
        assert not leaked, (seed, leaked, text)
        total += len(mark.used)
    assert total > 2000
