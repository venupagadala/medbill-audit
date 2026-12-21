import json
from pathlib import Path

import pdfplumber
import pytest
from medbill_contracts.models import Bill, Eob, Evidence, Sample
from medbill_data.layouts import money
from medbill_data.render import render_sample

DATA = Path(__file__).parents[1]
SAMPLES = sorted(path.parent for path in (DATA / "samples").glob("*/source.json"))
CODES = json.loads((DATA / "codeset/codes.json").read_text())
CONFLICTS = json.loads((DATA / "codeset/conflicts.json").read_text())


def load_bill(sample: Path) -> Bill:
    return Bill.model_validate_json((sample / "bill.json").read_text())


def load_eob(sample: Path) -> Eob | None:
    path = sample / "eob.json"
    return Eob.model_validate_json(path.read_text()) if path.exists() else None


def known[T](value: T | None) -> T:
    """Sample documents are complete, so every optional contract field is present."""
    assert value is not None
    return value


def text_at(pdf: Path, evidence: Evidence) -> str:
    box = evidence.box
    with pdfplumber.open(pdf) as document:
        page = document.pages[evidence.page - 1]
        return str(page.crop((box.x0, box.y0, box.x1, box.y1)).extract_text())


def test_samples_exist() -> None:
    assert SAMPLES


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda path: path.name)
class TestSample:
    def test_metadata(self, sample: Path) -> None:
        meta = Sample.model_validate_json((sample / "sample.json").read_text())
        assert meta.id == sample.name
        assert meta.hasEob == (sample / "eob.pdf").exists()

    def test_committed_files_match_the_source(self, sample: Path, tmp_path: Path) -> None:
        render_sample(sample, tmp_path)
        for generated in tmp_path.iterdir():
            assert generated.read_bytes() == (sample / generated.name).read_bytes(), generated.name

    def test_bill_adds_up(self, sample: Path) -> None:
        bill = load_bill(sample)
        totals = bill.totals
        charges = known(totals.chargesCents)
        assert sum(known(line.chargeCents) for line in bill.lines) == charges
        credits = (totals.adjustmentsCents or 0) + (totals.insurancePaidCents or 0)
        assert charges - credits == totals.patientDueCents

    def test_eob_adds_up(self, sample: Path) -> None:
        if eob := load_eob(sample):
            for line in eob.lines:
                owes = known(line.allowedCents) - known(line.planPaidCents)
                assert owes == line.patientOwesCents
            assert sum(known(line.patientOwesCents) for line in eob.lines) == eob.patientOwesCents

    def test_bill_evidence_points_at_the_value(self, sample: Path) -> None:
        bill = load_bill(sample)
        for line in bill.lines:
            text = text_at(sample / "bill.pdf", line.evidence)
            assert known(line.description) in text and money(known(line.chargeCents)) in text
        due = text_at(sample / "bill.pdf", known(bill.totals.patientDueEvidence))
        assert money(known(bill.totals.patientDueCents)) in due

    def test_eob_evidence_points_at_the_value(self, sample: Path) -> None:
        if eob := load_eob(sample):
            for line in eob.lines:
                text = text_at(sample / "eob.pdf", line.evidence)
                assert known(line.description) in text
                assert money(known(line.patientOwesCents)) in text
            owes = text_at(sample / "eob.pdf", known(eob.patientOwesEvidence))
            assert money(known(eob.patientOwesCents)) in owes

    def test_only_fictional_codes(self, sample: Path) -> None:
        codes = {entry["code"] for entry in CODES["codes"]}
        modifiers = {entry["code"] for entry in CODES["modifiers"]}
        for line in load_bill(sample).lines:
            assert line.code in codes
            assert set(line.modifiers or []) <= modifiers

    def test_answer_key_uses_real_lines(self, sample: Path) -> None:
        expected = json.loads((sample / "expected.json").read_text())
        ids = {line.id for line in load_bill(sample).lines}
        if eob := load_eob(sample):
            ids |= {line.id for line in eob.lines}
        for entry in expected["findings"] + expected["mustNotFlag"]:
            assert set(entry["lineIds"]) <= ids


def test_conflicts_use_known_codes() -> None:
    codes = {entry["code"] for entry in CODES["codes"]}
    assert all(code.startswith("DEMO-") for code in codes)
    for rule in CONFLICTS["conflicts"]:
        assert {rule["code"], rule["includes"]} <= codes
