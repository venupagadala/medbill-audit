import json
from pathlib import Path

import pdfplumber
import pytest
from medbill_contracts.models import Bill, Eob, Evidence, Sample
from medbill_data.render import money, render_sample

DATA = Path(__file__).parents[1]
SAMPLES = sorted(path.parent for path in (DATA / "samples").glob("*/source.json"))
CODES = json.loads((DATA / "codeset/codes.json").read_text())
CONFLICTS = json.loads((DATA / "codeset/conflicts.json").read_text())


def load_bill(sample: Path) -> Bill:
    return Bill.model_validate_json((sample / "bill.json").read_text())


def load_eob(sample: Path) -> Eob:
    return Eob.model_validate_json((sample / "eob.json").read_text())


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
        assert sum(line.chargeCents for line in bill.lines) == totals.chargesCents
        credits = (totals.adjustmentsCents or 0) + (totals.insurancePaidCents or 0)
        assert totals.chargesCents - credits == totals.patientDueCents

    def test_eob_adds_up(self, sample: Path) -> None:
        eob = load_eob(sample)
        for line in eob.lines:
            assert line.allowedCents - line.planPaidCents == line.patientOwesCents
        assert sum(line.patientOwesCents for line in eob.lines) == eob.patientOwesCents

    def test_evidence_points_at_the_value(self, sample: Path) -> None:
        bill, eob = load_bill(sample), load_eob(sample)
        for line in bill.lines:
            text = text_at(sample / "bill.pdf", line.evidence)
            assert line.description in text and money(line.chargeCents) in text
        for item in eob.lines:
            text = text_at(sample / "eob.pdf", item.evidence)
            assert item.description in text and money(item.patientOwesCents) in text
        assert bill.totals.patientDueEvidence and eob.patientOwesEvidence
        due = text_at(sample / "bill.pdf", bill.totals.patientDueEvidence)
        owes = text_at(sample / "eob.pdf", eob.patientOwesEvidence)
        assert money(bill.totals.patientDueCents) in due
        assert money(eob.patientOwesCents) in owes

    def test_only_fictional_codes(self, sample: Path) -> None:
        codes = {entry["code"] for entry in CODES["codes"]}
        modifiers = {entry["code"] for entry in CODES["modifiers"]}
        for line in load_bill(sample).lines:
            assert line.code in codes
            assert set(line.modifiers or []) <= modifiers

    def test_answer_key_uses_real_lines(self, sample: Path) -> None:
        expected = json.loads((sample / "expected.json").read_text())
        ids = {line.id for line in load_bill(sample).lines}
        ids |= {line.id for line in load_eob(sample).lines}
        for entry in expected["findings"] + expected["mustNotFlag"]:
            assert set(entry["lineIds"]) <= ids


def test_conflicts_use_known_codes() -> None:
    codes = {entry["code"] for entry in CODES["codes"]}
    assert all(code.startswith("DEMO-") for code in codes)
    for rule in CONFLICTS["conflicts"]:
        assert {rule["code"], rule["includes"]} <= codes
