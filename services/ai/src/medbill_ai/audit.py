"""Run all four checks on one bill. No model, network or clock is involved."""

from medbill_contracts.models import AuditResult, Bill, Eob, UnclearField

from medbill_ai import codeset
from medbill_ai.conflict import check_conflicts
from medbill_ai.duplicate import check_duplicates
from medbill_ai.eob import check_eob
from medbill_ai.price import check_prices

_CODESET = codeset.load()
RULES_VERSION = _CODESET.version  # Stored with every audit.


def run_checks(
    bill: Bill, eob: Eob | None, unclear: list[UnclearField], *, rows_omitted: bool
) -> AuditResult:
    """`unclear` is what extraction could not read. `rows_omitted` says that some printed
    charges of the bill are not among its lines."""
    if rows_omitted:
        unclear = [*unclear, UnclearField(path="/bill/lines/-", reason="Rows were omitted")]
    results = [
        check_duplicates(bill.lines, unclear),
        check_eob(bill, eob, unclear),
        check_prices(bill.lines, _CODESET.prices, unclear),
        check_conflicts(bill.lines, _CODESET.rules, unclear),
    ]
    return AuditResult(
        checks=[run for run, _ in results],
        findings=[finding for _, findings in results for finding in findings],
    )
