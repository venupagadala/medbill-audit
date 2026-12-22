"""Cells of a page, and the values that sit beside or under a field label."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from medbill_ai.pdf import Line, Word

SEGMENT_GAP = 10  # Points of space that separate two table cells or columns.
BELOW_POINTS = 30
COLUMN_SLACK = 40


@dataclass(frozen=True)
class Cell:
    """A run of words with no wide gap: one table cell or column entry."""

    line: int
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)

    @property
    def x0(self) -> float:
        return self.words[0].x0

    @property
    def y0(self) -> float:
        return self.words[0].y0


Rows = list[list[Cell]]


def split(lines: list[Line]) -> Rows:
    rows: Rows = []
    for number, line in enumerate(lines):
        groups: list[list[Word]] = []
        for word in line.words:
            if not groups or word.x0 - groups[-1][-1].x1 > SEGMENT_GAP:
                groups.append([])
            groups[-1].append(word)
        rows.append([Cell(number, tuple(group)) for group in groups])
    return rows


def below(rows: Rows, cell: Cell) -> list[Cell]:
    """Cells under `cell`, on the nearest line that has any in its column."""
    for row in rows[cell.line + 1 :]:
        near = [other for other in row if 0 < other.y0 - cell.y0 <= BELOW_POINTS]
        if not near:
            break
        if under := [other for other in near if abs(other.x0 - cell.x0) <= COLUMN_SLACK]:
            return under
    return []


def labelled(rows: Rows, labels: re.Pattern[str]) -> Iterator[tuple[str, str, bool]]:
    """(label name, value, inline) for every label and each place its value may be.

    A value written after the label is certain. Otherwise it is in the cell to the
    right or on the line below, and both are offered.
    """
    for row in rows:
        for position, cell in enumerate(row):
            found = list(labels.finditer(cell.text))
            for index, label in enumerate(found):
                kind = str(label.lastgroup)
                end = found[index + 1].start() if index + 1 < len(found) else len(cell.text)
                value = cell.text[label.end() : end].strip(" :#-")
                if value:
                    yield kind, value, True
                    continue
                for other in row[position + 1 : position + 2] + below(rows, cell):
                    if not labels.search(other.text) and ":" not in other.text:
                        yield kind, other.text, False
