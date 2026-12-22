"""Stand-ins shared by the tests: a recording provider and a PDF builder."""

import io
import json
import re
from collections.abc import Mapping
from pathlib import Path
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


RESPONSES = Path(__file__).parent / "responses"


class SampleModel:
    """Replies to each document of er-001 with the saved text, after raising any `errors`."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.asked: list[str] = []
        self.replies = {
            name: (RESPONSES / f"er-001-{name}.json").read_text() for name in ("bill", "eob")
        }

    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        name = "bill" if schema is BILL_SCHEMA else "eob"
        self.asked.append(name)
        if self.errors:
            raise self.errors.pop(0)
        return self.replies[name]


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
