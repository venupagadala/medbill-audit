"""Render sample documents to PDF and record where each value was drawn.

Usage: python -m medbill_data.render data/samples
"""

import json
import sys
from pathlib import Path
from typing import Any

from medbill_contracts.models import Bill, Eob
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

PAGE_WIDTH, PAGE_HEIGHT = letter
LEFT, RIGHT = 40, PAGE_WIDTH - 40
ROW_HEIGHT = 18
Column = tuple[str, float, bool]  # heading, x position, right-aligned

BILL_COLUMNS: list[Column] = [
    ("Date", 40, False),
    ("Time", 100, False),
    ("Code", 140, False),
    ("Mod", 205, False),
    ("Description", 240, False),
    ("Units", 470, True),
    ("Charge", RIGHT, True),
]
EOB_COLUMNS: list[Column] = [
    ("Date", 40, False),
    ("Service", 100, False),
    ("Billed", 340, True),
    ("Allowed", 415, True),
    ("Plan paid", 490, True),
    ("You owe", RIGHT, True),
]


def money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"


class Page:
    """One page, addressed from the top-left like the contract."""

    def __init__(self, path: Path, kind: str, title: str) -> None:
        self.canvas = Canvas(str(path), pagesize=letter, invariant=1)
        self.canvas.setTitle(title)
        self.kind = kind
        self.y = 50.0
        self.text(LEFT, title, size=16, bold=True)
        self.y += 24

    def text(
        self, x: float, value: str, *, size: int = 9, bold: bool = False, right: bool = False
    ) -> None:
        self.canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        draw = self.canvas.drawRightString if right else self.canvas.drawString
        draw(x, PAGE_HEIGHT - self.y, value)

    def line(self, value: str) -> None:
        self.text(LEFT, value)
        self.y += 14

    def row(
        self, columns: list[Column], values: list[str], *, bold: bool = False
    ) -> dict[str, Any]:
        if self.y > PAGE_HEIGHT - 60:
            raise ValueError("The document does not fit on one page")
        for (_, x, right), value in zip(columns, values, strict=True):
            self.text(x, value, bold=bold, right=right)
        return self._advance(LEFT)

    def total(self, label: str, cents: int) -> dict[str, Any]:
        self.text(340, label, bold=True)
        self.text(RIGHT, money(cents), bold=True, right=True)
        return self._advance(340)

    def _advance(self, x0: float) -> dict[str, Any]:
        box = {"x0": x0 - 2, "y0": self.y - 10, "x1": RIGHT + 2, "y1": self.y + 4}
        self.y += ROW_HEIGHT
        return {"document": self.kind, "page": 1, "box": box}

    def save(self) -> None:
        self.y = PAGE_HEIGHT - 30
        self.text(
            LEFT, "Fictional sample. Not a real patient, provider, plan or billing code.", size=8
        )
        self.canvas.save()


def render_bill(source: dict[str, Any], path: Path) -> Bill:
    page = Page(path, "bill", "Itemized hospital bill")
    page.line(source["provider"])
    page.line(f"Account: {source['accountNumber']}")
    page.line(f"Statement date: {source['statementDate']}")
    page.y += 12
    page.row(BILL_COLUMNS, [c[0] for c in BILL_COLUMNS], bold=True)
    lines = []
    for item in source["lines"]:
        evidence = page.row(
            BILL_COLUMNS,
            [
                item["serviceDate"],
                item.get("serviceTime", ""),
                item.get("code", ""),
                " ".join(item.get("modifiers", [])),
                item["description"],
                str(item["units"]),
                money(item["chargeCents"]),
            ],
        )
        lines.append({**item, "evidence": evidence})
    page.y += 12
    totals = source["totals"]
    page.total("Total charges", totals["chargesCents"])
    page.total("Adjustments", totals["adjustmentsCents"])
    page.total("Insurance paid", totals["insurancePaidCents"])
    due = page.total("Amount you owe", totals["patientDueCents"])
    page.save()
    return Bill.model_validate(
        {**source, "lines": lines, "totals": {**totals, "patientDueEvidence": due}}
    )


def render_eob(source: dict[str, Any], path: Path) -> Eob:
    page = Page(path, "eob", "Explanation of benefits - this is not a bill")
    page.line(source["plan"])
    page.line(f"Claim: {source['claimNumber']}")
    page.line(f"Provider: {source['provider']}")
    page.y += 12
    page.row(EOB_COLUMNS, [c[0] for c in EOB_COLUMNS], bold=True)
    lines = []
    for item in source["lines"]:
        amounts = ("billedCents", "allowedCents", "planPaidCents", "patientOwesCents")
        evidence = page.row(
            EOB_COLUMNS,
            [item["serviceDate"], item["description"], *(money(item[key]) for key in amounts)],
        )
        lines.append({**item, "evidence": evidence})
    page.y += 12
    owes = page.total("Total you owe", source["patientOwesCents"])
    page.save()
    return Eob.model_validate({**source, "lines": lines, "patientOwesEvidence": owes})


def render_sample(directory: Path, output: Path) -> None:
    source = json.loads((directory / "source.json").read_text())
    output.mkdir(parents=True, exist_ok=True)
    documents: dict[str, Bill | Eob] = {"bill": render_bill(source["bill"], output / "bill.pdf")}
    if "eob" in source:
        documents["eob"] = render_eob(source["eob"], output / "eob.pdf")
    for name, document in documents.items():
        text = document.model_dump_json(indent=2, exclude_none=True)
        (output / f"{name}.json").write_text(text + "\n")


def main() -> None:
    for source in sorted(Path(sys.argv[1]).glob("*/source.json")):
        render_sample(source.parent, source.parent)


if __name__ == "__main__":
    main()
