import json
import shutil
from pathlib import Path

import pytest
from ai_fakes import SUMMARY, UNSURE_BILL
from database import SAMPLES, planted_errors
from medbill_ai import audit, pipeline
from medbill_ai.precompute import compute
from medbill_contracts.models import AuditResult, Bill, Eob

SAMPLE = SAMPLES / "er-001"
COMMITTED = json.loads((SAMPLE / "results.json").read_text())


def test_the_committed_results_are_what_the_pipeline_gives() -> None:
    assert compute(SAMPLE) == COMMITTED
    assert COMMITTED["status"] == "ready"
    bill, eob = COMMITTED["extractions"]
    assert bill["unclearFields"] == eob["unclearFields"] == []
    assert len(Bill.model_validate(bill["data"]).lines) == 10
    assert Eob.model_validate(eob["data"]).patientOwesCents
    assert len(AuditResult.model_validate(COMMITTED["audit"]).checks) == 4
    assert planted_errors(COMMITTED["audit"])


@pytest.mark.parametrize(
    ("module", "name"), [(pipeline, "PIPELINE_VERSION"), (audit, "RULES_VERSION")]
)
def test_a_new_version_makes_the_committed_results_out_of_date(
    monkeypatch: pytest.MonkeyPatch, module: object, name: str
) -> None:
    monkeypatch.setattr(module, name, "next")
    assert compute(SAMPLE) != COMMITTED


def with_bill(tmp_path: Path, bill: bytes) -> Path:
    shutil.copytree(SAMPLE, tmp_path / "sample")
    (tmp_path / "sample/bill.pdf").write_bytes(bill)
    return tmp_path / "sample"


def test_an_unclear_sample_waits_for_the_user_and_has_no_audit(tmp_path: Path) -> None:
    results = compute(with_bill(tmp_path, UNSURE_BILL))
    assert results["status"] == "needs_review"
    assert "audit" not in results


def test_the_statement_of_a_bill_without_line_items_is_not_read(tmp_path: Path) -> None:
    """The worker stops there too: test_a_bill_without_line_items_is_not_itemized."""
    results = compute(with_bill(tmp_path, SUMMARY))
    assert results["status"] == "not_itemized"
    assert [extraction["kind"] for extraction in results["extractions"]] == ["bill"]
