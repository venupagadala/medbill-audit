"""The steps from documents to findings, without the job queue.

The worker and the command that computes sample results in advance both use these,
so the two cannot disagree.
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from medbill_contracts.models import (
    AuditResult,
    Bill,
    BillTotals,
    CaseStatus,
    DocumentKind,
    Eob,
    UnclearField,
)

from medbill_ai.audit import run_checks
from medbill_ai.extract import INSTRUCTIONS, SCHEMA, extract_bill, extract_eob
from medbill_ai.pdf import DocumentError
from medbill_ai.provider import Provider

PIPELINE_VERSION = "1"  # Change it whenever reading a document could give a different result.
PROMPT_VERSION = hashlib.sha256(json.dumps([INSTRUCTIONS, SCHEMA]).encode()).hexdigest()[:12]

OMITTED_BILL_ROW = "/bill/lines/-"
# Whole rows, or a whole statement: no value that a user could confirm. The checks report them.
_NOT_CONFIRMABLE = {OMITTED_BILL_ROW, "/eob/lines/-", "/eob"}


class CaseFailed(Exception):
    """The case cannot be processed. The message is shown to the user."""


@dataclass(frozen=True)
class Reading:
    """What was read from one document."""

    data: Bill | Eob
    unclear: list[UnclearField]
    model_used: bool = False


Readings = Mapping[DocumentKind, Reading]


def read_all(
    kinds: Iterable[DocumentKind],
    read: Callable[[DocumentKind], Reading],
    saved: Readings | None = None,
) -> dict[DocumentKind, Reading]:
    """Read the documents that are not in `saved`. `kinds` starts with the bill."""
    readings = dict(saved or {})
    for kind in kinds:
        bill = readings.get(DocumentKind.bill)
        if bill and not is_itemized(bill):
            break  # There is nothing to compare the statement with.
        if kind not in readings:
            readings[kind] = read(kind)
    return readings


def read_document(kind: DocumentKind, pdf: bytes, provider: Provider | None) -> Reading:
    """Without a provider, what only a model could settle stays unclear."""
    return _read_bill(pdf, provider) if kind is DocumentKind.bill else _read_eob(pdf, provider)


def _read_bill(pdf: bytes, provider: Provider | None) -> Reading:
    try:
        result = extract_bill(pdf, provider)
    except DocumentError as error:
        raise CaseFailed(str(error)) from None
    if not result.itemized:
        bill = result.bill or Bill(lines=[], totals=BillTotals())
        return Reading(bill, result.unclear, result.model_used)
    if result.bill is None or not result.bill.lines:
        raise CaseFailed("We could not make out the table of charges in this bill.")
    return Reading(result.bill, result.unclear, result.model_used)


def _read_eob(pdf: bytes, provider: Provider | None) -> Reading:
    """A statement that cannot be read does not stop the bill from being checked."""
    try:
        result = extract_eob(pdf, provider)
    except DocumentError as error:
        return unread_statement(str(error))
    return Reading(result.eob or Eob(lines=[]), result.unclear, result.model_used)


def unread_statement(reason: str) -> Reading:
    return Reading(Eob(lines=[]), [UnclearField(path="/eob", reason=reason)])


def is_itemized(bill: Reading) -> bool:
    return bool(bill.data.lines)  # `_read_bill` refuses an itemized bill without lines.


def is_unreadable(eob: Reading) -> bool:
    return any(field.path == "/eob" for field in eob.unclear)


def status_after_reading(readings: Readings) -> CaseStatus:
    if not is_itemized(readings[DocumentKind.bill]):
        return CaseStatus.not_itemized
    if any(f.path not in _NOT_CONFIRMABLE for r in readings.values() for f in r.unclear):
        return CaseStatus.needs_review
    return CaseStatus.checking


def check(readings: Readings) -> AuditResult:
    """The only place that runs the checks. `audit.RULES_VERSION` is saved with the result."""
    bill = readings[DocumentKind.bill].data
    statement = readings.get(DocumentKind.eob)
    eob = statement.data if statement and not is_unreadable(statement) else None
    if not isinstance(bill, Bill) or not isinstance(eob, Eob | None):
        raise TypeError("A document was saved as the wrong kind")
    unclear = [field for reading in readings.values() for field in reading.unclear]
    omitted = any(field.path == OMITTED_BILL_ROW for field in unclear)
    return run_checks(bill, eob, unclear, rows_omitted=omitted)
