"""Stand-ins shared by the tests: a recording provider and a PDF builder."""

import io
from collections.abc import Mapping
from typing import Any

from medbill_ai.mask import MaskedText
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas


class FakeProvider:
    """Replies with saved text and records exactly what it was given."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.sent = ""

    def complete(self, instructions: str, document: MaskedText, schema: Mapping[str, Any]) -> str:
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
