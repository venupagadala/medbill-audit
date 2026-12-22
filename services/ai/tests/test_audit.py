import json
from pathlib import Path

import pytest
from check_builders import bill, line, unread
from medbill_ai import codeset, score
from medbill_ai.audit import RULES_VERSION, run_checks
from medbill_contracts.models import Bill, CheckName, Eob, UnclearField
from medbill_data.generate import generate
from medbill_data.layouts import SPLITS

SAMPLE = Path(__file__).parents[3] / "data/samples/er-001"
# The order results are listed in.
ORDER = ["duplicate_charge", "eob_mismatch", "high_price", "code_conflict"]


def test_the_sample_gives_exactly_the_expected_findings_every_time() -> None:
    a_bill = Bill.model_validate_json((SAMPLE / "bill.json").read_bytes())
    statement = Eob.model_validate_json((SAMPLE / "eob.json").read_bytes())
    result = run_checks(a_bill, statement, [], rows_omitted=False)
    expected = json.loads((SAMPLE / "expected.json").read_bytes())["findings"]
    assert sorted(
        (f.check.value, f.lineIds, f.amountCents or 0) for f in result.findings
    ) == sorted((f["check"], f["lineIds"], f.get("amountCents", 0)) for f in expected)
    assert [run.check.value for run in result.checks] == ORDER
    assert [run.status.value for run in result.checks] == [
        "completed",
        "completed",
        "partial",  # One supplies line has no reference price.
        "completed",
    ]
    assert [f.id for f in result.findings] == [
        "duplicate_charge:bill-6+bill-7",
        "eob_mismatch:total",
        "high_price:bill-8",
        "code_conflict:bill-2+bill-3",
    ]
    assert result == run_checks(a_bill, statement, [], rows_omitted=False)
    for finding in result.findings:
        assert finding.title.startswith("Possible") and finding.evidence and finding.confidence


def test_every_check_is_listed_once_when_none_can_run() -> None:
    result = run_checks(bill(due=None), None, [], rows_omitted=False)
    assert [run.check for run in result.checks] == [CheckName(name) for name in ORDER]
    assert all(run.status == "not_run" and run.reason for run in result.checks)
    assert result.findings == []


def test_omitted_rows_leave_no_check_completed() -> None:
    result = run_checks(bill(line(1)), None, [], rows_omitted=True)
    assert [run.status.value for run in result.checks] == [
        "partial",
        "not_run",
        "partial",
        "partial",
    ]


def test_an_unread_value_reaches_the_checks() -> None:
    result = run_checks(
        bill(line(1), line(2)), None, unread("/bill/lines/1/code"), rows_omitted=False
    )
    assert result.findings == []


def test_rules_and_prices_load_with_their_version() -> None:
    loaded = codeset.load()
    assert RULES_VERSION == loaded.version == "demo-1"
    assert loaded.prices["DEMO-101"] == 32000 and "DEMO-901" not in loaded.prices
    assert len(loaded.rules) == 4


def test_the_adapter_refuses_files_of_different_versions(tmp_path: Path) -> None:
    (tmp_path / "codes.json").write_text('{"version": "a", "codes": []}')
    (tmp_path / "conflicts.json").write_text('{"version": "b", "conflicts": []}')
    with pytest.raises(ValueError, match="different versions"):
        codeset.load(tmp_path)


@pytest.mark.parametrize("split", SPLITS)
def test_every_planted_error_is_found_on_a_small_generated_set(split: str, tmp_path: Path) -> None:
    generate(tmp_path, split, 16, 7)
    samples, totals = score.score(tmp_path / split)
    assert samples == 16
    for check, counts in totals.items():
        assert counts["planted"] == counts["found"] > 0, check
        assert not counts["missed"] + counts["false_alarms"] + counts["must_not_flag_hit"], check


def test_the_score_command_fails_on_a_miss(tmp_path: Path) -> None:
    generate(tmp_path, "test", 8, 7)
    assert score.main([str(tmp_path / "test")]) == 0
    for key in (tmp_path / "test").glob("*/expected.json"):
        planted = {"check": "high_price", "lineIds": ["bill-99"]}
        key.write_text(json.dumps({"findings": [planted], "mustNotFlag": []}))
    assert score.main([str(tmp_path / "test")]) == 1


def test_flagging_a_valid_case_is_counted_and_fails_the_command(tmp_path: Path) -> None:
    generate(tmp_path, "test", 8, 7)
    for path in (tmp_path / "test").glob("*/expected.json"):
        answers = json.loads(path.read_bytes())
        answers["mustNotFlag"] = answers["findings"]
        path.write_text(json.dumps(answers))
    _, totals = score.score(tmp_path / "test")
    assert totals["high_price"]["must_not_flag_hit"] > 0
    assert not totals["high_price"]["missed"] + totals["high_price"]["false_alarms"]
    assert score.main([str(tmp_path / "test")]) == 1


def test_line_charges_that_miss_their_total_leave_no_check_completed() -> None:
    unclear = [UnclearField(path="/bill/totals/chargesCents", value="99000", reason="x")]
    result = run_checks(bill(line(1)), None, unclear, rows_omitted=False)
    assert [run.status.value for run in result.checks] == [
        "partial",
        "not_run",
        "partial",
        "partial",
    ]
