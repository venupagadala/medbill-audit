"""Stand-ins shared by the tests: a recording provider and a PDF builder."""

import io
from collections.abc import Mapping
from typing import Any

from medbill_ai.table import TableText
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas


class FakeProvider:
    """Replies with saved text and records exactly what it was given."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.sent = ""

    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        self.sent = document.numbered()
        return self.reply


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


COLUMNS = (40, 130, 220, 380, 450)  # Date, code, description, units, amount.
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
