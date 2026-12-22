"""Small bills and statements for testing the checks."""

from medbill_contracts.models import (
    Bill,
    BillLine,
    Box,
    DocumentKind,
    Eob,
    EobLine,
    Evidence,
    UnclearField,
)

EVIDENCE = Evidence(document=DocumentKind.bill, page=1, box=Box(x0=0, y0=0, x1=1, y1=1))


def line(number: int, **changes: object) -> BillLine:
    values: dict[str, object] = {
        "id": f"bill-{number}",
        "serviceDate": "2026-10-14",
        "serviceTime": "19:05",
        "code": "DEMO-301",
        "description": "Chest image",
        "units": 1,
        "chargeCents": 14000,
        "evidence": EVIDENCE,
    }
    return BillLine.model_validate({**values, **changes})


def bill(*lines: BillLine, due: int | None = 5000, **header: object) -> Bill:
    totals = {"patientDueCents": due, "patientDueEvidence": EVIDENCE}
    return Bill.model_validate({"lines": list(lines), "totals": totals, **header})


def eob_line(number: int, **changes: object) -> EobLine:
    values: dict[str, object] = {
        "id": f"eob-{number}",
        "serviceDate": "2026-10-14",
        "description": "Chest image",
        "billedCents": 14000,
        "evidence": EVIDENCE,
    }
    return EobLine.model_validate({**values, **changes})


def eob(*lines: EobLine, owes: int | None = 3000, **header: object) -> Eob:
    values = {"lines": list(lines), "patientOwesCents": owes, "patientOwesEvidence": EVIDENCE}
    return Eob.model_validate({**values, **header})


def unread(*paths: str) -> list[UnclearField]:
    return [UnclearField(path=path, reason="unreadable") for path in paths]
