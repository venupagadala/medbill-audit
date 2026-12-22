import json
import shutil
from pathlib import Path

import pytest
from ai_fakes import RESPONSES, SUMMARY
from database import SAMPLES
from medbill_ai import audit, pipeline
from medbill_ai.precompute import compute
from medbill_contracts.models import AuditResult, Bill, Eob

SAMPLE = SAMPLES / "er-001"
COMMITTED = json.loads((SAMPLE / "results.json").read_text())


def test_the_committed_results_are_what_the_pipeline_gives() -> None:
    assert compute(SAMPLE, RESPONSES) == COMMITTED
    bill, eob = COMMITTED["extractions"]
    assert len(Bill.model_validate(bill["data"]).lines) == 10
    assert Eob.model_validate(eob["data"]).patientOwesCents
    assert len(AuditResult.model_validate(COMMITTED["audit"]).checks) == 4


@pytest.mark.parametrize(
    ("module", "name"), [(pipeline, "PIPELINE_VERSION"), (audit, "RULES_VERSION")]
)
def test_a_new_version_makes_the_committed_results_out_of_date(
    monkeypatch: pytest.MonkeyPatch, module: object, name: str
) -> None:
    monkeypatch.setattr(module, name, "next")
    assert compute(SAMPLE, RESPONSES) != COMMITTED


def test_replies_saved_for_another_prompt_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "PROMPT_VERSION", "next")
    with pytest.raises(ValueError, match="another prompt"):
        compute(SAMPLE, RESPONSES)


def test_an_unclear_sample_waits_for_the_user_and_has_no_audit(tmp_path: Path) -> None:
    shutil.copytree(RESPONSES, tmp_path, dirs_exist_ok=True)
    reply = json.loads((tmp_path / "er-001-bill.json").read_text())
    reply["lines"][0]["charge"] = "$999.00"
    (tmp_path / "er-001-bill.json").write_text(json.dumps(reply))
    results = compute(SAMPLE, tmp_path)
    assert results["status"] == "needs_review"
    assert "audit" not in results


def test_the_statement_of_a_bill_without_line_items_is_not_read(tmp_path: Path) -> None:
    """The worker stops there too: test_a_bill_without_line_items_is_not_itemized."""
    shutil.copytree(SAMPLE, tmp_path / "sample")
    (tmp_path / "sample/bill.pdf").write_bytes(SUMMARY)
    results = compute(tmp_path / "sample", RESPONSES)
    assert results["status"] == "not_itemized"
    assert [extraction["kind"] for extraction in results["extractions"]] == ["bill"]
