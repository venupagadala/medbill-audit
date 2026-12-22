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
from medbill_ai.extract import extract_bill, extract_eob
from medbill_data.generate import write_sample
from medbill_data.layouts import BILL_LAYOUTS, EOB_LAYOUTS, Layout

FIELD_OF_KEY = {
    "charge": "billed",
    "billed": "billed",
    "discount": "discount",
    "allowed": "allowed",
    "rate": "allowed",
    "paid": "planPaid",
    "owes": "owes",
}
TYPED = ("serviceDate", "serviceTime", "code", "modifiers", "units")
AMOUNTS = ("chargeCents", "billedCents", "allowedCents", "planPaidCents", "patientOwesCents")


def word(chance: random.Random) -> str:
    return "Z" + "".join(chance.choices(string.ascii_lowercase, k=3))


def renamed(layout: Layout, chance: random.Random, titled: bool) -> tuple[Layout, dict[str, str]]:
    """The layout under made-up headings, and the field each made-up amount heading stands for."""
    columns, fields = [], {}
    words: set[str] = set()
    while len(words) < len(layout.columns):
        words.add(word(chance))
    for column, made_up in zip(layout.columns, sorted(words), strict=True):
        heading = made_up if titled else ""
        columns.append(column._replace(heading=heading))
        if column.key in FIELD_OF_KEY:
            fields[heading] = FIELD_OF_KEY[column.key]
    return replace(layout, columns=tuple(columns)), fields


@pytest.mark.parametrize("titled", [True, False], ids=["made-up headings", "no headings"])
@pytest.mark.parametrize("split", ["training", "validation"])
def test_rows_are_read_whatever_the_columns_are_called(
    tmp_path: Path, split: str, titled: bool
) -> None:
    seed = random.SystemRandom().randrange(10**6)
    print("seed", seed)
    chance = random.Random(seed)  # noqa: S311
    bills = [layout for layout in BILL_LAYOUTS if layout.split == split]
    eobs = [layout for layout in EOB_LAYOUTS if layout.split == split]
    printed = found = 0
    for number in range(3 * len(bills)):
        bill_layout, bill_fields = renamed(bills[number % len(bills)], chance, titled)
        eob_layout, eob_fields = renamed(chance.choice(eobs), chance, titled)
        folder = tmp_path / str(number)
        has_eob = write_sample(folder, chance, bill_layout, eob_layout, (), False)
        documents: list[tuple[str, Any, dict[str, str]]] = [("bill", extract_bill, bill_fields)]
        if has_eob:
            documents.append(("eob", extract_eob, eob_fields))
        for kind, extract, fields in documents:
            truth = json.loads((folder / f"{kind}.json").read_text())
            provider = FakeProvider(fields)
            result = extract((folder / f"{kind}.pdf").read_bytes(), provider)
            document = getattr(result, kind)
            assert document, (seed, number, kind, result.unclear[0].reason)
            lines = [x.model_dump(mode="json") for x in document.lines]
            printed += len(truth["lines"])
            found += len(lines)
            single = len({f for f in fields.values()}) <= 1 and kind == "bill"
            for read, wanted in zip(lines, truth["lines"], strict=True):
                where = (seed, number, kind, read, wanted)
                for name in TYPED:
                    if wanted.get(name):
                        assert read[name] == wanted[name], where
                assert read["description"] is None, where
                for name in AMOUNTS:
                    if name in wanted:
                        expected = wanted[name] if titled or single else read[name]
                        assert read[name] == expected, where
            # Only headings and kinds are asked about, never a value.
            for text in provider.sent:
                for row in truth["lines"]:
                    for value in (row["description"], row.get("code", "DEMO"), row["serviceDate"]):
                        assert value not in text
    print(f"{split} titled={titled}: rows {found}/{printed}")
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


def shape(seed: int) -> tuple[list[list[Text]], Markers, dict[str, str]]:
    chance = random.Random(seed)  # noqa: S311
    mark = Markers(chance)
    kinds = ["date", "word", "amount", "amount"]
    kinds += chance.sample(["time", "code", "number", "word"], chance.randint(1, 3))
    chance.shuffle(kinds)
    width = 540 // len(kinds)
    at = tuple(36.0 + width * index for index in range(len(kinds)))
    titles = [word(chance) for _ in kinds]
    person = chance.choice([None, "Patient", "Member ID", "Date of birth"])
    if person:
        titles[kinds.index("word")] = person
    fields = {
        title: "billed" for title, kind in zip(titles, kinds, strict=True) if kind == "amount"
    }
    fields = dict(list(fields.items())[:1])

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
    return [page, second], mark, fields


def test_no_cell_value_is_ever_sent() -> None:
    asked = total = 0
    for seed in range(150):
        pages, mark, fields = shape(seed)
        provider = FakeProvider(fields)
        extract_bill(make_pdf(*pages), provider)
        for text in provider.sent:
            asked += 1
            upper = text.upper()
            leaked = [value for value in mark.used if value.upper() in upper]
            assert not leaked, (seed, leaked, text)
            assert not re.search(r"\d{3}|\$|\d\.\d|\d:\d|patient|member|birth", text, re.I), text
        total += len(mark.used)
    assert asked > 100 and total > 5000


def test_a_line_of_names_is_not_taken_for_the_heading_of_another_table() -> None:
    at = (40.0, 130.0, 220.0, 380.0, 460.0)
    page = [(40.0, 182.0, "Alda Quorn and family")]
    for y in (200, 218):
        page += line(y, "2026-10-14", "DEMO-301", "Chest image", "$10.00", "$140.00", at=at)
    provider = FakeProvider()
    extract_bill(make_pdf(page), provider)
    assert provider.sent == []


@pytest.mark.parametrize("below", ["the heading", "a row"])
def test_a_line_of_names_is_never_sent_as_headings(below: str) -> None:
    at = (40.0, 130.0, 220.0, 380.0, 460.0)
    names = ("Alda", "Bram", "Cara", "Dov", "Esme")
    page = line(200, "Zorp", "Blat", "Quix", "Mumf", "Plim", at=at)
    if below == "the heading":
        page += line(218, *names, at=at)
    for y in (236, 254, 272) if below == "the heading" else (218, 254, 272):
        page += line(y, "2026-10-14", "DEMO-301", "Chest image", "$10.00", "$140.00", at=at)
    if below == "a row":
        page += line(236, *names, at=at)
    provider = FakeProvider()
    extract_bill(make_pdf(page), provider)
    assert provider.sent
    for name in names:
        assert name not in provider.sent[0]
