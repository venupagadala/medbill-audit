"""Render sample documents to PDF and record where each value was drawn.

Usage: python -m medbill_data.render data/samples
"""

import json
import sys
from pathlib import Path
from typing import Any

from medbill_contracts.models import Bill, Eob
from reportlab.pdfgen.canvas import Canvas

from medbill_data.layouts import (
    BILL_CLASSIC,
    DEPARTMENTS,
    EOB_CLASSIC,
    Column,
    Layout,
)
from medbill_data.patients import Patient

LEFT, MARGIN = 40, 40
ROW_HEIGHT = 18
FONTS = {
    "Helvetica": ("Helvetica", "Helvetica-Bold"),
    "Times": ("Times-Roman", "Times-Bold"),
    "Courier": ("Courier", "Courier-Bold"),
}
NOTICE = "Fictional sample. Not a real patient, provider, plan or billing code."


class Page:
    """A document, addressed from the top-left of the current page like the contract."""

    def __init__(self, path: Path, kind: str, layout: Layout) -> None:
        self.canvas = Canvas(str(path), pagesize=layout.page_size, invariant=1)
        self.canvas.setTitle(layout.title)
        self.kind = kind
        self.layout = layout
        width, self.height = layout.page_size
        self.right = width - MARGIN
        self.number = 1
        self.table: tuple[Column, ...] = ()
        self.y = 50.0
        self.text(LEFT, layout.title, size=16, bold=True)
        self.y += 24

    def text(
        self, x: float, value: str, *, size: int = 9, bold: bool = False, right: bool = False
    ) -> None:
        self.canvas.setFont(FONTS[self.layout.font][bold], size)
        draw = self.canvas.drawRightString if right else self.canvas.drawString
        draw(x, self.height - self.y, value)

    def line(self, value: str) -> None:
        self.text(LEFT, value)
        self.y += 14

    def block(self, x: float, values: list[str]) -> None:
        for value in values:
            self.text(x, value)
            self.y += 14

    def fit(self, extra: float = 0) -> None:
        """Start a new page, repeating any open table's headings, if there is no room."""
        if self.y + extra <= self.height - 60:
            return
        self._footer()
        self.canvas.showPage()
        self.number += 1
        self.y = 40.0
        self.text(LEFT, f"{self.layout.title} (page {self.number})", bold=True)
        self.y += 24
        if self.table:
            self.headings(self.table)

    def headings(self, columns: tuple[Column, ...]) -> None:
        self.table = ()
        self.row(columns, [c.heading for c in columns], bold=True)
        self.table = columns

    def row(
        self, columns: tuple[Column, ...], values: list[str], *, bold: bool = False
    ) -> dict[str, Any]:
        depth = max(column.dy for column in columns)
        self.fit(depth)
        top = self.y
        edges: dict[float, list[tuple[float, float]]] = {}
        for column, value in zip(columns, values, strict=True):
            if value:
                width = self.canvas.stringWidth(value, FONTS[self.layout.font][bold], 9)
                start = column.x - width if column.right else column.x
                edges.setdefault(column.dy, []).append((start, start + width))
            self.y = top + column.dy
            self.text(column.x, value, bold=bold, right=column.right)
        for spans in edges.values():
            spans.sort()
            pairs = zip(spans, spans[1:], strict=False)
            if any(a[1] + 2 > b[0] for a, b in pairs) or spans[-1][1] > self.right + 1:
                raise ValueError(f"{self.layout.name}: columns overlap")
        self.y = top
        box = self._advance(LEFT, self.right, depth)
        if self.layout.rules:
            self.canvas.setLineWidth(0.25)
            rule = self.height - (self.y - 12.5)
            self.canvas.line(LEFT, rule, self.right, rule)
        return box

    def total(self, label: str, value: str) -> dict[str, Any]:
        self.fit()
        x0 = self.layout.totals_x
        x1 = self.right if x0 + 232 > self.right else x0 + 232
        self.text(x0, label, bold=True)
        self.text(x1, value, bold=True, right=True)
        return self._advance(x0, x1)

    def _advance(self, x0: float, x1: float, depth: float = 0) -> dict[str, Any]:
        box = {"x0": x0 - 2, "y0": self.y - 10, "x1": x1 + 2, "y1": self.y + depth + 4}
        self.y += ROW_HEIGHT + depth
        return {"document": self.kind, "page": self.number, "box": box}

    def _footer(self) -> None:
        self.y = self.height - 30
        self.text(LEFT, NOTICE, size=8)

    def save(self) -> None:
        self._footer()
        self.canvas.save()


def _header(
    page: Page, first: str, references: list[str], patient: Patient | None, after: list[str]
) -> None:
    layout = page.layout
    person: list[str] = []
    if patient:
        person = [
            f"{layout.patient_label}: {printed_name(patient, layout)}",
            *(patient[key] for key in ("street", "unit", "city") if patient[key]),
            f"{layout.birth_label}: {layout.day(patient['birthDate'])}",
            f"{layout.member_label}: {patient['memberNumber']}",
        ]
    page.line(first)
    top = page.y
    if layout.header == "split":
        page.y = top - 14
        page.block(page.right - 200, references)
        page.y = max(page.y, top)
        page.block(LEFT, [*after, *person])
    elif layout.header == "patient_right":
        page.block(LEFT, [*references, *after])
        left_end, page.y = page.y, top
        # A long line moves the column left so that it stays on the page.
        widths = [page.canvas.stringWidth(v, FONTS[layout.font][False], 9) for v in person]
        page.block(page.right - max([200, *widths]), person)
        page.y = max(page.y, left_end)
    else:
        page.block(LEFT, [*references, *after, *person])
    page.y += 12


def printed_name(patient: Patient, layout: Layout) -> str:
    if layout.surname_first:
        parts = (patient["surname"], patient["given"], patient["suffix"])
        return ", ".join(part for part in parts if part)
    return patient["name"]


def _cells(columns: tuple[Column, ...], values: dict[str, str]) -> list[str]:
    return [values[column.key] for column in columns]


def _section(layout: Layout, line: dict[str, Any]) -> str | None:
    if layout.group == "department":
        return DEPARTMENTS[line["code"].removeprefix("DEMO-")[0]]
    if layout.group == "date":
        return layout.day(line["serviceDate"])
    return None


def _bill_rows(page: Page, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    layout = page.layout
    page.headings(layout.columns)
    lines = []
    subtotal = 0
    for index, item in enumerate(items):
        section = _section(layout, item)
        if section and (index == 0 or section != _section(layout, items[index - 1])):
            page.fit(2 * ROW_HEIGHT)
            page.text(LEFT, section, bold=True)
            page.y += ROW_HEIGHT
            subtotal = 0
        modifiers = item.get("modifiers", [])
        time = item.get("serviceTime")
        values = {
            "date": layout.day(item["serviceDate"]),
            "time": layout.clock(time) if time else "",
            "code": item.get("code", ""),
            "mod": " ".join(modifiers),
            "codemod": "-".join([item.get("code", ""), *modifiers]),
            "desc": item["description"],
            "units": str(item["units"]),
            "charge": layout.money(item["chargeCents"]),
        }
        lines.append({**item, "evidence": page.row(layout.columns, _cells(layout.columns, values))})
        subtotal += item["chargeCents"]
        last = index + 1 == len(items) or section != _section(layout, items[index + 1])
        if layout.subtotals and section and last:
            page.fit()
            page.text(LEFT, f"Subtotal, {section}: {layout.money(subtotal)}")
            page.y += ROW_HEIGHT
    page.table = ()
    return lines


def _bill_totals(page: Page, totals: dict[str, Any]) -> dict[str, Any]:
    layout = page.layout
    keys = ("chargesCents", "adjustmentsCents", "insurancePaidCents", "patientDueCents")
    rows = list(zip(keys, layout.total_labels, strict=True))
    if layout.due_first:
        rows = rows[-1:] + rows[:-1]
    boxes = {}
    for key, label in rows:
        value = layout.money(totals[key])
        if key in ("adjustmentsCents", "insurancePaidCents"):
            value = layout.credit_format.format(value)
        boxes[key] = page.total(label, value)
    return boxes["patientDueCents"]


def render_bill(
    source: dict[str, Any],
    path: Path,
    layout: Layout = BILL_CLASSIC,
    patient: Patient | None = None,
) -> Bill:
    page = Page(path, "bill", layout)
    references = [
        f"{layout.account_label}: {source['accountNumber']}",
        f"{layout.date_label}: {layout.day(source['statementDate'])}",
    ]
    _header(page, source["provider"], references, patient, [])
    totals = source["totals"]
    due = None
    if layout.totals_top:
        due = _bill_totals(page, totals)
        page.y += 12
    lines: list[dict[str, Any]] = []
    if source["lines"]:
        lines = _bill_rows(page, source["lines"])
    else:
        page.line("This is a balance summary. Ask the billing office for an itemized bill.")
    page.y += 12
    due = due or _bill_totals(page, totals)
    page.save()
    return Bill.model_validate(
        {**source, "lines": lines, "totals": {**totals, "patientDueEvidence": due}}
    )


def render_eob(
    source: dict[str, Any],
    path: Path,
    layout: Layout = EOB_CLASSIC,
    patient: Patient | None = None,
) -> Eob:
    page = Page(path, "eob", layout)
    references = [f"{layout.account_label}: {source['claimNumber']}"]
    _header(page, source["plan"], references, patient, [f"Provider: {source['provider']}"])

    def total() -> dict[str, Any]:
        return page.total(layout.total_labels[-1], layout.money(source["patientOwesCents"]))

    owes = None
    if layout.totals_top:
        owes = total()
        page.y += 12
    page.headings(layout.columns)
    lines = []
    for item in source["lines"]:
        values = {
            "date": layout.day(item["serviceDate"]),
            "desc": item["description"],
            "billed": layout.money(item["billedCents"]),
            "discount": layout.money(item["billedCents"] - item["allowedCents"]),
            "allowed": layout.money(item["allowedCents"]),
            "paid": layout.money(item["planPaidCents"]),
            "owes": layout.money(item["patientOwesCents"]),
        }
        lines.append({**item, "evidence": page.row(layout.columns, _cells(layout.columns, values))})
    page.table = ()
    page.y += 12
    owes = owes or total()
    page.save()
    return Eob.model_validate({**source, "lines": lines, "patientOwesEvidence": owes})


def write_documents(output: Path, documents: dict[str, Bill | Eob]) -> None:
    for name, document in documents.items():
        text = document.model_dump_json(indent=2, exclude_none=True)
        (output / f"{name}.json").write_text(text + "\n")


def render_sample(directory: Path, output: Path) -> None:
    source = json.loads((directory / "source.json").read_text())
    output.mkdir(parents=True, exist_ok=True)
    documents: dict[str, Bill | Eob] = {"bill": render_bill(source["bill"], output / "bill.pdf")}
    if "eob" in source:
        documents["eob"] = render_eob(source["eob"], output / "eob.pdf")
    write_documents(output, documents)


def main() -> None:
    for source in sorted(Path(sys.argv[1]).glob("*/source.json")):
        render_sample(source.parent, source.parent)


if __name__ == "__main__":
    main()
