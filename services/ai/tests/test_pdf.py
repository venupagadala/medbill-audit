import io

import pytest
from ai_fakes import ITEM, charges, make_pdf, rows
from medbill_ai import pdf, table
from medbill_ai.pdf import DocumentError, parse
from medbill_ai.table import prepare_pdf
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas


def test_lines_are_numbered_across_pages_with_positions() -> None:
    lines = parse(make_pdf([(300, 50, "right"), (40, 50, "left")], rows("second page")))
    assert [(line.page, line.text) for line in lines] == [(1, "left right"), (2, "second page")]
    assert lines[0].words[0].x0 == pytest.approx(40)


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"x" * (pdf.MAX_BYTES + 1), "file_too_large"),
        (b"not a pdf", "unreadable"),
        (make_pdf(*[rows("page")] * (pdf.MAX_PAGES + 1)), "too_many_pages"),
        (make_pdf([]), "no_text"),
        (make_pdf(*[rows(*["word " * 20] * 38)] * 10), "too_much_text"),
        (make_pdf(rows("a" * (pdf.MAX_WORD_CHARS + 1))), "too_much_text"),
    ],
    ids=["large", "broken", "pages", "scan", "text", "word"],
)
def test_bad_files_are_refused(data: bytes, code: str) -> None:
    with pytest.raises(DocumentError) as refused:
        prepare_pdf(data)
    assert refused.value.code == code


def test_a_slow_file_is_stopped() -> None:
    with pytest.raises(DocumentError) as refused:
        prepare_pdf(make_pdf(rows("page")), timeout=0.001)
    assert refused.value.code == "too_slow"


def hidden_text_pdf(rotation: int) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=letter, invariant=1)
    canvas.setPageRotation(rotation)
    canvas.setFont("Helvetica", 9)
    canvas.drawString(40, 560, "seen")
    canvas.drawString(-300, 560, "offpage")
    canvas.drawString(40, 900, "above")
    canvas.setFont("Helvetica", 1)
    canvas.drawString(40, 520, "tiny")
    canvas.setFont("Helvetica", 9)
    unpainted = canvas.beginText(40, 480)
    unpainted.setTextRenderMode(3)
    unpainted.textOut("unpainted")
    unpainted.setTextRenderMode(0)  # The mode outlives the text object.
    canvas.drawText(unpainted)
    canvas.saveState()
    canvas.setFillAlpha(0)
    canvas.drawString(40, 440, "transparent")
    canvas.restoreState()
    canvas.setFillColorRGB(1, 1, 1)
    canvas.drawString(40, 400, "white")
    canvas.setFillColorRGB(0, 0, 0)
    canvas.rect(30, 340, 200, 30, fill=1)
    canvas.setFillColorRGB(1, 1, 1)
    canvas.drawString(40, 350, "banner")
    canvas.save()
    return buffer.getvalue()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_text_a_reader_cannot_see_is_dropped(rotation: int) -> None:
    text = " ".join(line.text for line in parse(hidden_text_pdf(rotation)))
    for word in ("offpage", "above", "tiny", "unpainted", "transparent", "white"):
        assert word not in text and word[::-1] not in text
    if rotation == 0:
        assert "seen" in text and "banner" in text
    else:
        assert text


def test_tables_are_found_in_the_child_process(monkeypatch: pytest.MonkeyPatch) -> None:
    def in_this_process(lines: object) -> None:
        raise AssertionError("Detection ran outside the limits")

    monkeypatch.setattr(table, "prepare", in_this_process)
    assert prepare_pdf(make_pdf(charges(ITEM))).charges
