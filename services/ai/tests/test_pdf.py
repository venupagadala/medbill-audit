import pytest
from ai_fakes import make_pdf, rows
from medbill_ai import pdf
from medbill_ai.pdf import DocumentError, read_pdf


def test_lines_are_numbered_across_pages_with_positions() -> None:
    lines = read_pdf(make_pdf([(300, 50, "right"), (40, 50, "left")], rows("second page")))
    assert [(line.page, line.text) for line in lines] == [(1, "left right"), (2, "second page")]
    assert lines[0].words[0].x0 == pytest.approx(40)


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"x" * (pdf.MAX_BYTES + 1), "file_too_large"),
        (b"not a pdf", "unreadable"),
        (make_pdf(*[rows("page")] * (pdf.MAX_PAGES + 1)), "too_many_pages"),
        (make_pdf([]), "no_text"),
        (make_pdf(*[rows(*["word " * 40] * 38)] * 4), "too_much_text"),
        (make_pdf(rows("a" * (pdf.MAX_WORD_CHARS + 1))), "too_much_text"),
    ],
    ids=["large", "broken", "pages", "scan", "text", "word"],
)
def test_bad_files_are_refused(data: bytes, code: str) -> None:
    with pytest.raises(DocumentError) as refused:
        read_pdf(data)
    assert refused.value.code == code


def test_a_slow_file_is_stopped() -> None:
    with pytest.raises(DocumentError) as refused:
        read_pdf(make_pdf(rows("page")), timeout=0.001)
    assert refused.value.code == "too_slow"
