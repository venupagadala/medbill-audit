"""Stand-ins shared by the tests: a recording provider and a PDF builder."""

import io
import json
import re
from collections.abc import Mapping
from typing import Any

from medbill_ai.columns import TableText
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas


class FakeProvider:
    """Names columns by their headings, and records exactly what it was given."""

    def __init__(self, fields: Mapping[str, str] | None = None, reply: str | None = None) -> None:
        self.fields = fields or {}
        self.reply = reply
        self.sent: list[str] = []

    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        text = document.numbered()
        self.sent.append(text)
        if self.reply is not None:
            return self.reply
        found = re.findall(r'^Column (\d+): [a-z ]+; "([^"]*)"', text, re.MULTILINE)
        return json.dumps(
            {
                "columns": [
                    {"column": int(number), "field": self.fields.get(heading, "unknown")}
                    for number, heading in found
                ]
            }
        )


Text = tuple[float, float, str]  # x and y from the top-left, then the text.


def make_pdf(*pages: list[Text]) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=letter, invariant=1)
    for page in pages:
        canvas.setFont("Helvetica", 9)
        for x, y, text in page:
            canvas.drawString(x, letter[1] - y, text)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def rows(*texts: str) -> list[Text]:
    return [(40, 60 + 18 * index, text) for index, text in enumerate(texts)]


def line(y: float, *values: str, at: tuple[float, ...]) -> list[Text]:
    return [(x, y, value) for x, value in zip(at, values, strict=True) if value]


COLUMNS = (40.0, 130.0, 220.0, 380.0, 450.0)  # Date, code, description, units, amount.
HEADING = ("Date", "Code", "Description", "Qty", "Amount")


def cells(y: float, *values: str) -> list[Text]:
    return [(x, y, value) for x, value in zip(COLUMNS, values, strict=False) if value]


def charges(*items: tuple[str, ...], top: float = 200) -> list[Text]:
    """A charge table: a heading, then one line for each item."""
    page = cells(top, *HEADING)
    for index, item in enumerate(items, start=1):
        page += cells(top + 18 * index, *item)
    return page


ITEM = ("2026-10-14", "DEMO-301", "Chest image", "1", "$140.00")

# A bill that lists no charges.
SUMMARY = make_pdf(rows("Example Clinic", "Total charges $50.00", "Amount due $50.00"))

# A bill and a statement with one column each that only a model can name. The model's
# answer makes both completely clear.
_BILL_AT = (40.0, 130.0, 220.0, 340.0, 380.0, 460.0)
_BILL_ROW = ("2026-10-14", "DEMO-301", "Chest image", "1", "$10.00", "$140.00")
UNSURE_BILL = make_pdf(
    rows("Example Clinic", "Account number: SAMPLE-0002", "Statement date: 2026-10-20")
    + line(200, "Date", "Code", "Description", "Qty", "Balance", "Standard rate", at=_BILL_AT)
    + line(218, *_BILL_ROW, at=_BILL_AT)
    + line(236, *_BILL_ROW, at=_BILL_AT)
    + line(280, "Total charges", "$280.00", at=(300, 460))
    + line(298, "Amount due", "$280.00", at=(300, 460))
)
_EOB_AT = (40.0, 130.0, 250.0, 330.0, 410.0, 490.0)
UNSURE_EOB = make_pdf(
    rows("Plan: Example Health Plan", "Claim number: SAMPLE-0003", "Provider: Example Clinic")
    + line(200, "Date", "Service", "Charges", "Allowed", "Plan paid", "Balance", at=_EOB_AT)
    + line(218, "2026-10-14", "Chest image", "$280.00", "$100.00", "$70.00", "$30.00", at=_EOB_AT)
    + line(260, "Amount you owe", "$30.00", at=(330, 490))
)


class ColumnModel(FakeProvider):
    """Names the unsure columns correctly, after raising any `errors`."""

    def __init__(self, *errors: Exception) -> None:
        super().__init__()
        self.errors = list(errors)
        self.asked: list[str] = []

    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        bill = "standard rate" in document.numbered()
        self.asked.append("bill" if bill else "eob")
        self.fields = {"standard rate": "billed"} if bill else {"balance": "owes"}
        if self.errors:
            raise self.errors.pop(0)
        return super().complete(instructions, document, schema)
