"""Headings nobody listed, and the guarantee about what a model is given."""

import json
import random
import re
import string
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from ai_fakes import FakeProvider, Text, line, make_pdf
from medbill_ai.columns import WORDS
from medbill_ai.extract import extract_bill, extract_eob
from medbill_data.generate import write_sample
from medbill_data.layouts import BILL_LAYOUTS, EOB_LAYOUTS, Layout

TYPED = ("serviceDate", "serviceTime", "code", "modifiers", "units")
AMOUNTS = ("chargeCents", "billedCents", "allowedCents", "planPaidCents", "patientOwesCents")


def word(chance: random.Random) -> str:
    return "Z" + "".join(chance.choices(string.ascii_lowercase, k=3))


def renamed(layout: Layout, chance: random.Random, titled: bool) -> Layout:
    """The layout under made-up headings."""
    columns = []
    words: set[str] = set()
    while len(words) < len(layout.columns):
        words.add(word(chance))
    for column, made_up in zip(layout.columns, sorted(words), strict=True):
        columns.append(column._replace(heading=made_up if titled else ""))
    return replace(layout, columns=tuple(columns))


@pytest.mark.parametrize("titled", [True, False], ids=["made-up headings", "no headings"])
@pytest.mark.parametrize("split", ["training", "validation"])
def test_rows_are_read_and_nothing_guessed_whatever_the_columns_are_called(
    tmp_path: Path, split: str, titled: bool
) -> None:
    chance = random.Random(20261221)  # noqa: S311
    bills = [layout for layout in BILL_LAYOUTS if layout.split == split]
    eobs = [layout for layout in EOB_LAYOUTS if layout.split == split]
    printed = found = 0
    for number in range(3 * len(bills)):
        bill_layout = renamed(bills[number % len(bills)], chance, titled)
        eob_layout = renamed(chance.choice(eobs), chance, titled)
        folder = tmp_path / str(number)
        has_eob = write_sample(folder, chance, bill_layout, eob_layout, (), False)
        documents: list[tuple[str, Any]] = [("bill", extract_bill)]
        if has_eob:
            documents.append(("eob", extract_eob))
        for kind, extract in documents:
            truth = json.loads((folder / f"{kind}.json").read_text())
            provider = FakeProvider()
            result = extract((folder / f"{kind}.pdf").read_bytes(), provider)
            document = getattr(result, kind)
            assert document, (number, kind, result.unclear[0].reason)
            lines = [x.model_dump(mode="json") for x in document.lines]
            printed += len(truth["lines"])
            found += len(lines)
            for read, wanted in zip(lines, truth["lines"], strict=True):
                for name in (*TYPED, *AMOUNTS):
                    assert read.get(name) in (None, wanted.get(name)), (number, kind, name)
                assert read["description"] is None
                assert all(read.get(name) is None for name in AMOUNTS)
            assert provider.sent == []  # No heading holds a listed word.
    assert found == printed > 50


# The guarantee: whatever a cell holds, it is never sent.


class Markers:
    """Values of every kind that stand for private data, each different."""

    def __init__(self, chance: random.Random) -> None:
        self.chance = chance
        self.used: list[str] = []

    def make(self, kind: str) -> str:
        number = self.chance.randint
        value = {
            "word": lambda: word(self.chance),
            "date": lambda: f"2026-{number(1, 12):02d}-{number(13, 28)}",
            "time": lambda: f"{number(13, 23)}:{number(13, 59)}",
            "code": lambda: f"DEMO-{number(100, 999)}",
            "number": lambda: str(number(100, 999)),
            "amount": lambda: f"${number(1000, 9999)}.{number(10, 99)}",
        }[kind]()
        self.used.append(value)
        return value


KINDS = ("word", "date", "time", "code", "number", "amount")


def shape(seed: int) -> tuple[list[list[Text]], Markers]:
    chance = random.Random(seed)  # noqa: S311
    mark = Markers(chance)
    kinds = ["date", "word", "amount", "amount"]
    kinds += chance.sample(["time", "code", "number", "word"], chance.randint(1, 3))
    chance.shuffle(kinds)
    width = 540 // len(kinds)
    at = tuple(36.0 + width * index for index in range(len(kinds)))
    listed = ["Standard", "Rate", "Balance", "Benefit", "Network", "Item"]
    titles = [
        chance.choice([word(chance), f"{word(chance)} {chance.choice(listed)}"]) for _ in kinds
    ]
    person = chance.choice([None, "Patient", "Member ID", "Date of birth"])
    if person:
        titles[kinds.index("word")] = person

    def table_line(y: float) -> list[Text]:
        return line(y, *[mark.make(kind) for kind in kinds], at=at)

    page: list[Text] = [(36.0, 40.0, f"{mark.make('word')} {mark.make('word')}")]
    page += [(36.0, 58.0, f"Patient: {mark.make('word')}"), (36.0, 76.0, mark.make("number"))]
    page += line(100, *titles, at=at)
    y = 118.0
    for _ in range(chance.randint(2, 6)):
        page += table_line(y)
        y += 18
        if chance.random() < 0.6:
            page += [(chance.choice(at) + 8, y, mark.make(chance.choice(KINDS)))]
            y += 18
    page += [(36.0, y, f"TOTAL FOR {mark.make('word')}"), (at[-1], y, mark.make("amount"))]
    page += [(36.0, y + 18, "Balance due"), (at[-1], y + 18, mark.make("amount"))]
    page += table_line(y + 90)
    second = table_line(40.0) + [(36.0, 58.0, mark.make("word"))]
    return [page, second], mark


# All that security rule 2 allows: a kind, listed heading words and comparisons.
ALLOWED = re.compile(
    r"Column \d{1,2}: (?:date|time|code|modifier|whole number|amount|text)"
    r'; (?:"[^"]*"|unknown heading)'
    r"(?:; (?:never larger than|always equal to) column \d{1,2})*"
    r"|Identify: \d{1,2}(?:, \d{1,2})*"
)


def test_no_cell_value_is_ever_sent() -> None:
    asked = total = 0
    for seed in range(150):
        pages, mark = shape(seed)
        provider = FakeProvider()
        extract_bill(make_pdf(*pages), provider)
        for text in provider.sent:
            asked += 1
            upper = text.upper()
            leaked = [value for value in mark.used if value.upper() in upper]
            assert not leaked, (seed, leaked, text)
            assert all(ALLOWED.fullmatch(part) for part in text.splitlines()), text
            for heading in re.findall(r'"([^"]*)"', text):
                assert set(heading.split()) <= WORDS | {"?", "/"}, (seed, heading)
            assert not re.search(r"\d{3}|\$|\d\.\d|\d:\d|patient|member|birth", text, re.I), text
        total += len(mark.used)
    assert asked > 100 and total > 5000


NAMES = ("Alda", "Bram", "Cara", "Dov", "Esme")
AT = (40.0, 130.0, 220.0, 380.0, 460.0)
ROW = ("2026-10-14", "DEMO-301", "Chest image", "$10.00", "$140.00")
UNNAMED = ("Date", "Code", "Description", "Balance", "Standard rate")


def asked(page: list[Text]) -> str:
    provider = FakeProvider()
    extract_bill(make_pdf(page), provider)
    return "".join(provider.sent)


@pytest.mark.parametrize(
    "shape",
    ["above the headings", "under the headings", "within the rows", "as headings"],
)
def test_a_name_is_never_sent_as_a_heading_word(shape: str) -> None:
    page = [(40.0, 70.0, "Subscriber: Zelda Quorn")]
    if shape == "above the headings":
        page += line(182, "Bram", "Claim detail", "In network", at=AT[:3])
    page += line(200, *(NAMES if shape == "as headings" else UNNAMED), at=AT)
    if shape == "under the headings":
        page += line(212, *NAMES, at=AT)
    page += line(230, *ROW, at=AT)
    page += line(248, *(NAMES if shape == "within the rows" else ROW), at=AT)
    page += line(266, *ROW, at=AT)
    text = asked(page)
    assert bool(text) != (shape == "as headings")
    for name in (*NAMES, "Zelda", "Quorn"):
        assert name not in text


def test_the_question_has_a_length_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    page = line(200, *UNNAMED, at=AT) + line(218, *ROW, at=AT)
    assert asked(page)
    monkeypatch.setattr("medbill_ai.columns.MAX_QUESTION_CHARS", 50)
    assert asked(page) == ""
