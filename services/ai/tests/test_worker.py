"""The worker against a real Postgres, with a fake model."""

import hashlib
import json
import logging
import shutil
import subprocess  # noqa: S404
import sys
import uuid
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

import psycopg
import pytest
from ai_fakes import (
    ITEM,
    SUMMARY,
    UNSURE_BILL,
    UNSURE_EOB,
    ColumnModel,
    charges,
    line,
    make_pdf,
    rows,
)
from database import SAMPLES, Database, planted_errors, until
from medbill_ai import extract, pipeline, worker
from medbill_ai.audit import RULES_VERSION
from medbill_ai.jobs import Queue
from medbill_ai.pipeline import (
    PIPELINE_VERSION,
    PROMPT_VERSION,
    Reading,
    check,
    status_after_reading,
)
from medbill_ai.provider import Provider, ProviderError
from medbill_ai.table import prepare_pdf
from medbill_ai.worker import Worker
from medbill_contracts.models import Bill, DocumentKind, Eob, UnclearField
from test_jobs import holding

BUSY = ProviderError("busy", temporary=True)
LIMIT = 100

prepared = cache(prepare_pdf)


@pytest.fixture(autouse=True)
def read_each_pdf_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Parsing starts a process each time, and these tests are not about it."""
    monkeypatch.setattr(extract, "prepare_pdf", prepared)


def make_worker(
    db: Database, model: Provider | None = None, samples: Path = SAMPLES, limit: int = LIMIT
) -> Worker:
    return Worker(db.url, samples, model, "fake-model" if model else None, limit)


def folder(tmp_path: Path, bill: bytes, eob: bytes | None = None) -> Path:
    (tmp_path / "er-001").mkdir()
    (tmp_path / "er-001/bill.pdf").write_bytes(bill)
    if eob:
        (tmp_path / "er-001/eob.pdf").write_bytes(eob)
    return tmp_path


@pytest.fixture
def unsure(tmp_path: Path) -> Path:
    """Samples whose bill and statement each have a column that only a model can name."""
    return folder(tmp_path, UNSURE_BILL, UNSURE_EOB)


def unclear_paths(db: Database, kind: str) -> set[str]:
    fields = db.one("SELECT unclear_fields FROM app.extractions WHERE kind = %s", kind)
    return {field["path"] for field in fields}


def versions(db: Database) -> list[Any]:
    return db.all(
        """SELECT kind, pipeline_version, model_version, prompt_version FROM app.extractions
        ORDER BY kind"""
    )


def saved(db: Database, case: uuid.UUID, table: str) -> Any:
    return db.one(f"SELECT data FROM app.{table} WHERE case_id = %s", case)  # noqa: S608


def test_an_extract_job_goes_from_documents_to_findings(db: Database) -> None:
    case, model = db.add_case(), ColumnModel()
    assert make_worker(db, model).run_waiting() is None

    assert db.state(case) == ("ready", "done", 1)
    assert model.asked == [] and db.all("SELECT FROM app.model_calls") == []
    assert versions(db) == [
        ("bill", PIPELINE_VERSION, None, None),
        ("eob", PIPELINE_VERSION, None, None),
    ]
    audit = saved(db, case, "audits")
    assert [run["check"] for run in audit["checks"]] == [
        "duplicate_charge",
        "eob_mismatch",
        "high_price",
        "code_conflict",
    ]
    assert all(run["status"] == "completed" or run["reason"] for run in audit["checks"])
    assert planted_errors(audit)
    assert db.one("SELECT rules_version FROM app.audits") == RULES_VERSION


def saved_bill(db: Database) -> Any:
    return db.one("SELECT data FROM app.extractions WHERE kind = 'bill'")


def test_a_model_that_was_asked_is_counted_and_recorded(db: Database, unsure: Path) -> None:
    case, model = db.add_case(unsure), ColumnModel()
    make_worker(db, model, unsure).run_waiting()
    assert db.state(case) == ("ready", "done", 1)
    assert model.asked == ["bill", "eob"]
    assert db.one("SELECT calls FROM app.model_calls") == 2
    assert versions(db) == [
        ("bill", PIPELINE_VERSION, "fake-model", PROMPT_VERSION),
        ("eob", PIPELINE_VERSION, "fake-model", PROMPT_VERSION),
    ]
    assert [line["chargeCents"] for line in saved_bill(db)["lines"]] == [14000, 14000]


def test_each_step_tells_the_user_what_happened_without_bill_text(db: Database) -> None:
    case = db.add_case()
    make_worker(db).run_waiting()
    events = db.events(case)
    assert events[:4] == [
        "We are reading your documents.",
        "We read your bill and found 10 charges.",
        "We read your insurance statement.",
        "We are checking your bill for possible errors.",
    ]
    assert events[4].startswith("We finished checking your bill and found ")
    assert len(events) == 5
    for text in ("DEMO-", "$", "Example Valley", "SAMPLE-0001", "image"):
        assert text not in " ".join(events)


def test_without_a_model_the_unclear_values_wait_for_the_user(db: Database, unsure: Path) -> None:
    case = db.add_case(unsure)
    make_worker(db, None, unsure).run_waiting()
    assert db.state(case) == ("needs_review", "done", 1)
    assert unclear_paths(db, "bill") == {"/bill/lines/0/chargeCents", "/bill/lines/1/chargeCents"}
    assert "/eob/lines/0/patientOwesCents" in unclear_paths(db, "eob")
    assert [line["code"] for line in saved_bill(db)["lines"]] == ["DEMO-301", "DEMO-301"]
    assert db.events(case)[-1] == worker.NEEDS_REVIEW.message
    assert db.all("SELECT FROM app.audits") == []
    assert versions(db) == [
        ("bill", PIPELINE_VERSION, None, None),
        ("eob", PIPELINE_VERSION, None, None),
    ]
    assert db.all("SELECT FROM app.model_calls") == []


@pytest.mark.parametrize("path", ["/bill/lines/-", "/eob/lines/-", "/eob"])
def test_left_out_rows_have_nothing_to_confirm_so_the_checks_report_them(path: str) -> None:
    evidence = {"document": "bill", "page": 1, "box": {"x0": 0, "y0": 0, "x1": 1, "y1": 1}}
    line = {"id": "bill-1", "serviceDate": "2026-10-14", "code": "DEMO-301", "units": 1}
    bill = Bill.model_validate(
        {"lines": [{**line, "chargeCents": 100, "evidence": evidence}], "totals": {}}
    )
    left_out = [UnclearField(path=path, reason="Left out")]
    in_bill = path.startswith("/bill")
    readings = {
        DocumentKind.bill: Reading(bill, left_out if in_bill else []),
        DocumentKind.eob: Reading(Eob(lines=[]), [] if in_bill else left_out),
    }
    assert status_after_reading(readings) == "checking"
    duplicates = check(readings).checks[0]
    assert duplicates.status == ("partial" if in_bill else "completed")


def bill_with(*extra: Any) -> bytes:
    return make_pdf(
        rows("Example Clinic", "Account number: SAMPLE-0002", "Statement date: 2026-10-20")
        + charges(ITEM, ITEM)
        + list(extra)
        + line(310, "Total charges", "$280.00", at=(300, 450))
        + line(328, "Amount due", "$280.00", at=(300, 450))
    )


@pytest.mark.parametrize(
    ("bill", "status"),
    [
        (bill_with(), "completed"),
        (bill_with((220, 264, "Adjustable brace"), (450, 264, "$35.00")), "partial"),
    ],
    ids=["every row read", "a row left out"],
)
def test_the_saved_checks_say_when_a_row_was_left_out(
    db: Database, tmp_path: Path, bill: bytes, status: str
) -> None:
    def statuses() -> dict[str, str]:
        checks = saved(db, case, "audits")["checks"]
        return {run["check"]: run["status"] for run in checks}

    samples = folder(tmp_path, bill)
    case = db.add_case(samples)
    make_worker(db, samples=samples).run_waiting()
    assert db.state(case) == ("ready", "done", 1)
    assert statuses() == {
        "duplicate_charge": status,
        "eob_mismatch": "not_run",
        "high_price": status,
        "code_conflict": status,
    }
    # A check job reads what was saved, and must say the same.
    db.run("DELETE FROM app.audits")
    db.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, 'check')", case)
    make_worker(db, samples=samples).run_waiting()
    assert statuses()["duplicate_charge"] == status


def test_a_bill_without_line_items_is_not_itemized(db: Database, tmp_path: Path) -> None:
    samples = folder(tmp_path, SUMMARY, (SAMPLES / "er-001/eob.pdf").read_bytes())
    case = db.add_case(samples)
    make_worker(db, samples=samples).run_waiting()
    assert db.state(case) == ("not_itemized", "done", 1)
    assert [kind for kind, *_ in versions(db)] == ["bill"]  # The statement would not be used.
    assert db.events(case)[-1] == worker.NOT_ITEMIZED.message


# Charges without column headings, so nothing says what the numbers mean.
UNRECOGNISED = make_pdf(rows("10/14/2026 DEMO-301 Chest image 1 140.00"))


@pytest.mark.parametrize("statement", [b"not a PDF", UNRECOGNISED], ids=["no PDF", "no table"])
def test_an_unreadable_statement_does_not_stop_the_checks(
    db: Database, tmp_path: Path, statement: bytes
) -> None:
    samples = folder(tmp_path, (SAMPLES / "er-001/bill.pdf").read_bytes(), statement)
    case = db.add_case(samples)
    make_worker(db, samples=samples).run_waiting()
    assert db.state(case)[0] == "ready"
    assert worker.EOB_UNREADABLE.message in db.events(case)
    checks = {run["check"]: run for run in saved(db, case, "audits")["checks"]}
    assert checks["eob_mismatch"]["status"] == "not_run"


@pytest.mark.parametrize(
    ("bill", "reason"),
    [
        (b"not a PDF", "could not be read as a PDF"),
        (UNRECOGNISED, "could not make out the table"),
    ],
    ids=["no PDF", "no table"],
)
def test_an_unreadable_bill_fails_at_once_with_the_reason(
    db: Database, tmp_path: Path, bill: bytes, reason: str
) -> None:
    samples = folder(tmp_path, bill)
    case = db.add_case(samples)
    make_worker(db, samples=samples).run_waiting()
    assert db.state(case) == ("failed", "failed", 1)
    shown = db.one("SELECT failure_reason FROM app.cases")
    assert reason in shown
    assert db.events(case)[-1] == shown


def test_a_check_job_uses_what_the_user_confirmed(db: Database, unsure: Path) -> None:
    case = db.add_case(unsure)
    make_worker(db, None, unsure).run_waiting()
    # What the API does when the user confirms.
    db.run("UPDATE app.extractions SET unclear_fields = '[]'")
    db.run(
        """UPDATE app.extractions SET data = jsonb_set(jsonb_set(data, '{lines,0,chargeCents}',
            '14000'), '{lines,1,chargeCents}', '14000') WHERE kind = 'bill'"""
    )
    db.run("UPDATE app.cases SET status = 'checking'")
    db.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, 'check')", case)
    model = ColumnModel()
    make_worker(db, model, unsure).run_waiting()
    assert db.state(case) == ("ready", "done", 1)
    assert model.asked == []
    audit = saved(db, case, "audits")
    assert audit["checks"][0]["status"] == "completed"
    assert ["bill-1", "bill-2"] in [finding["lineIds"] for finding in audit["findings"]]
    assert [line["chargeCents"] for line in saved_bill(db)["lines"]] == [14000, 14000]


def test_a_temporary_model_error_is_tried_again_later(db: Database, unsure: Path) -> None:
    case, model = db.add_case(unsure), ColumnModel(BUSY, BUSY)
    work = make_worker(db, model, unsure)
    wait = work.run_waiting()
    assert wait and 50 < wait <= 60
    assert db.state(case) == ("extracting", "queued", 1)
    db.skip_delay()
    wait = work.run_waiting()
    assert wait and 290 < wait <= 300
    db.skip_delay()
    assert work.run_waiting() is None
    assert db.state(case) == ("ready", "done", 3)
    assert db.events(case).count(worker.TRY_LATER.message) == 1
    assert db.events(case).count(worker.READING.message) == 1


def user_retries(db: Database, case: uuid.UUID) -> None:
    """What the API does when the user asks to try again."""
    db.run("UPDATE app.cases SET status = 'queued', failure_reason = NULL WHERE id = %s", case)
    db.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, 'extract')", case)


def assert_failed_and_a_retry_asks_again(
    db: Database, samples: Path, case: uuid.UUID, reason: str, attempts: int = 1
) -> None:
    assert db.state(case) == ("failed", "failed", attempts)
    assert db.one("SELECT failure_reason FROM app.cases") == db.events(case)[-1] == reason
    assert versions(db) == []
    user_retries(db, case)
    model = ColumnModel()
    make_worker(db, model, samples).run_waiting()
    assert model.asked == ["bill", "eob"]
    assert db.state(case) == ("ready", "done", 1)


def test_a_model_that_stays_busy_fails_the_third_attempt(db: Database, unsure: Path) -> None:
    case, model = db.add_case(unsure), ColumnModel(*[BUSY] * 9)
    for _ in range(3):
        make_worker(db, model, unsure).run_waiting()
        db.skip_delay()
    assert model.asked == ["bill"] * 3
    assert_failed_and_a_retry_asks_again(db, unsure, case, worker.STILL_BUSY, attempts=3)


def test_a_permanent_model_error_fails_at_once(
    db: Database, unsure: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    case, model = db.add_case(unsure), ColumnModel(ProviderError("Gemini returned HTTP 400"))
    make_worker(db, model, unsure).run_waiting()
    assert model.asked == ["bill"]
    assert "outcome=Gemini returned HTTP 400" in caplog.text
    assert_failed_and_a_retry_asks_again(db, unsure, case, worker.MODEL_FAILED)


def test_the_daily_limit_fails_the_case_until_the_next_day(db: Database, unsure: Path) -> None:
    case, model = db.add_case(unsure), ColumnModel()
    db.run("INSERT INTO app.model_calls VALUES ((now() AT TIME ZONE 'UTC')::date, 5)")
    make_worker(db, model, unsure, limit=5).run_waiting()
    assert model.asked == [] and db.one("SELECT calls FROM app.model_calls") == 5
    db.run("UPDATE app.model_calls SET day = day - 1")
    assert_failed_and_a_retry_asks_again(db, unsure, case, worker.LIMIT_REACHED)


def test_the_daily_limit_does_not_stop_a_bill_that_needs_no_model(db: Database) -> None:
    case = db.add_case()
    db.run("INSERT INTO app.model_calls VALUES ((now() AT TIME ZONE 'UTC')::date, 5)")
    make_worker(db, ColumnModel(), limit=5).run_waiting()
    assert db.state(case) == ("ready", "done", 1)


@pytest.mark.parametrize("limit", [LIMIT, 1], ids=["permanent error", "daily limit"])
def test_a_failure_on_the_statement_keeps_the_bill(db: Database, unsure: Path, limit: int) -> None:
    case = db.add_case(unsure)
    model = FailingAtTheStatement(ProviderError("Gemini returned HTTP 400"))
    make_worker(db, model, unsure, limit).run_waiting()
    assert db.state(case) == ("failed", "failed", 1)
    assert versions(db) == [("bill", PIPELINE_VERSION, "fake-model", PROMPT_VERSION)]
    user_retries(db, case)
    later = ColumnModel()
    make_worker(db, later, unsure).run_waiting()
    assert later.asked == ["eob"]
    assert db.state(case) == ("ready", "done", 1)


@pytest.mark.parametrize("reason", [worker.LIMIT_REACHED, worker.STILL_BUSY, worker.MODEL_FAILED])
def test_a_reason_says_when_to_try_again_without_technical_detail(reason: str) -> None:
    assert "Please try again" in reason or "please try again tomorrow" in reason
    for word in ("Gemini", "model", "HTTP", "API", "key", "provider", "error"):
        assert word.lower() not in reason.lower()


def test_a_later_attempt_does_not_read_the_bill_again(db: Database, unsure: Path) -> None:
    case, model = db.add_case(unsure), FailingAtTheStatement(BUSY)
    make_worker(db, model, unsure).run_waiting()
    assert db.state(case) == ("extracting", "queued", 1)
    db.skip_delay()
    make_worker(db, model, unsure).run_waiting()
    assert model.asked == ["bill", "eob", "eob"]
    assert db.state(case)[0] == "ready"


def test_a_reading_by_another_version_is_not_reused(db: Database, unsure: Path) -> None:
    case = db.add_case(unsure)
    make_worker(db, ColumnModel(), unsure).run_waiting()
    for column in ("pipeline_version", "model_version", "prompt_version"):
        db.run(f"UPDATE app.extractions SET {column} = 'old' WHERE kind = 'bill'")  # noqa: S608
        db.run("UPDATE app.jobs SET status = 'queued', attempts = 0")
        model = ColumnModel()
        make_worker(db, model, unsure).run_waiting()
        assert model.asked == ["bill"], column
        assert db.state(case) == ("ready", "done", 1)


def run_again(db: Database, model: ColumnModel | None, samples: Path) -> None:
    db.run("UPDATE app.jobs SET status = 'queued', attempts = 0")
    make_worker(db, model, samples).run_waiting()


def test_a_reading_without_a_model_is_replaced_once_one_is_set(db: Database, unsure: Path) -> None:
    case = db.add_case(unsure)
    make_worker(db, None, unsure).run_waiting()
    assert db.state(case)[0] == "needs_review"
    model = ColumnModel()
    run_again(db, model, unsure)
    assert model.asked == ["bill", "eob"]
    assert db.state(case)[0] == "ready"


def test_without_a_model_any_reading_by_the_same_pipeline_is_reused(
    db: Database, unsure: Path
) -> None:
    case = db.add_case(unsure)
    make_worker(db, ColumnModel(), unsure).run_waiting()
    db.run("UPDATE app.extractions SET prompt_version = 'old'")
    run_again(db, None, unsure)
    assert db.state(case)[0] == "ready"
    assert [model for _, _, model, _ in versions(db)] == ["fake-model", "fake-model"]

    db.run("UPDATE app.extractions SET pipeline_version = 'old'")
    run_again(db, None, unsure)
    assert db.state(case)[0] == "needs_review"
    assert [model for _, _, model, _ in versions(db)] == [None, None]


def test_an_unexpected_error_is_retried_and_leaks_nothing(
    db: Database, unsure: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    case, model = db.add_case(unsure), ColumnModel(*[ValueError("MARKER") for _ in range(3)])
    for _ in range(3):
        make_worker(db, model, unsure).run_waiting()
        db.skip_delay()
    assert db.state(case) == ("failed", "failed", 3)
    assert db.one("SELECT failure_reason FROM app.cases") == worker.OUR_FAULT
    everything = caplog.text + str(db.all("SELECT * FROM app.jobs, app.cases, app.case_events"))
    assert "ValueError" in caplog.text
    for text in ("MARKER", "Example Clinic", "DEMO-", "password"):
        assert text not in everything


OUTSIDE = "../../pyproject.toml"


@pytest.mark.parametrize(
    ("path", "content"),
    [(OUTSIDE, (SAMPLES / OUTSIDE).read_bytes()), ("er-001/bill.pdf", b"another file")],
    ids=["outside the directory", "changed since the case was made"],
)
def test_only_the_case_s_own_files_are_read(db: Database, path: str, content: bytes) -> None:
    case = db.add_case()
    sha256 = hashlib.sha256(content).hexdigest()
    db.run("UPDATE app.documents SET storage_path = %s, content_sha256 = %s", path, sha256)
    make_worker(db).run_waiting()
    assert versions(db) == []
    assert db.state(case) == ("extracting", "queued", 1)


def kill_readers(monkeypatch: pytest.MonkeyPatch, first: int, last: int) -> None:
    """Kill the real PDF child as soon as it starts, from the first to the last one given."""
    started = 0

    class Killed(subprocess.Popen[bytes]):
        def __init__(self, *args: Any, **options: Any) -> None:
            nonlocal started
            super().__init__(*args, **options)
            started += 1
            if first <= started <= last:
                self.kill()

    monkeypatch.setattr(extract, "prepare_pdf", prepare_pdf)
    monkeypatch.setattr(subprocess, "Popen", Killed)


@pytest.mark.parametrize("child", [1, 2], ids=["bill", "statement"])
def test_a_killed_pdf_reader_is_tried_again(
    db: Database, monkeypatch: pytest.MonkeyPatch, child: int
) -> None:
    kill_readers(monkeypatch, child, child)
    case, work = db.add_case(), make_worker(db)
    work.run_waiting()
    assert db.state(case) == ("extracting", "queued", 1)
    db.skip_delay()
    work.run_waiting()
    assert db.state(case) == ("ready", "done", 2)
    assert "We read your insurance statement." in db.events(case)


def test_a_pdf_reader_that_fails_to_start_is_tried_again(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Interrupted while Python starts, the child exits with 1 and says nothing of the file."""
    false = shutil.which("false")
    assert false and subprocess.run([false]).returncode == 1  # noqa: S603, PLW1510
    monkeypatch.setattr(extract, "prepare_pdf", prepare_pdf)
    monkeypatch.setattr(sys, "executable", false)
    case = db.add_case()
    make_worker(db).run_waiting()
    assert db.state(case) == ("extracting", "queued", 1)


def test_a_bill_whose_reader_is_always_killed_fails_with_a_true_reason(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    kill_readers(monkeypatch, 1, 3)
    case, work = db.add_case(), make_worker(db)
    for _ in range(3):
        work.run_waiting()
        db.skip_delay()
    assert db.state(case) == ("failed", "failed", 3)
    assert db.one("SELECT failure_reason FROM app.cases") == worker.READER_KILLED


def test_a_statement_whose_reader_is_always_killed_is_left_out(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    kill_readers(monkeypatch, 2, 4)  # The bill is read once, by the first child.
    case, work = db.add_case(), make_worker(db)
    for _ in range(3):
        work.run_waiting()
        db.skip_delay()
    assert db.state(case) == ("ready", "done", 3)
    assert worker.EOB_UNREADABLE.message in db.events(case)


class FailingAtTheStatement(ColumnModel):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    def complete(self, *args: Any) -> str:
        if self.asked == ["bill"]:
            self.errors = [self.error]
        return super().complete(*args)


def test_a_cancelled_statement_does_not_hold_up_other_jobs(db: Database, unsure: Path) -> None:
    first, second = db.add_case(unsure), db.add_case(unsure)
    model = ColumnModel(psycopg.errors.QueryCanceled("MARKER"))
    make_worker(db, model, unsure).run_waiting()
    assert db.state(first) == ("extracting", "queued", 1)
    assert db.state(second) == ("ready", "done", 1)


def test_a_failure_that_cannot_be_saved_does_not_hold_up_other_jobs(
    db: Database, unsure: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = db.add_case(unsure), db.add_case(unsure)

    def deadlock(*args: object) -> None:
        raise psycopg.errors.DeadlockDetected

    monkeypatch.setattr(Queue, "put_back", deadlock)
    make_worker(db, ColumnModel(BUSY), unsure).run_waiting()
    assert db.state(first) == ("extracting", "running", 1)  # Left to the lease.
    assert db.state(second) == ("ready", "done", 1)


@pytest.mark.parametrize(
    ("broken", "status"), [(DocumentKind.bill, "failed"), (DocumentKind.eob, "ready")]
)
def test_text_that_postgres_cannot_store_is_not_tried_again(
    db: Database, monkeypatch: pytest.MonkeyPatch, broken: DocumentKind, status: str
) -> None:
    real_read = pipeline.read_document

    def read(kind: DocumentKind, pdf: bytes, provider: Provider | None) -> Reading:
        reading = real_read(kind, pdf, provider)
        if kind is broken:
            reading.data.provider = "a\0b"
        return reading

    monkeypatch.setattr(pipeline, "read_document", read)
    case = db.add_case()
    make_worker(db).run_waiting()
    assert db.state(case)[::2] == (status, 1)
    if broken is DocumentKind.bill:
        assert db.one("SELECT failure_reason FROM app.cases") == worker.NOT_STORABLE
    else:
        assert worker.EOB_UNREADABLE.message in db.events(case)
        assert saved(db, case, "audits")["checks"][1]["status"] == "not_run"


def test_a_lost_connection_ends_the_run_and_the_lease_covers_the_job(
    db: Database, unsure: Path
) -> None:
    class Disconnecting(ColumnModel):
        def complete(self, *args: Any) -> str:
            db.run(
                """SELECT pg_terminate_backend(pid) FROM pg_stat_activity
                WHERE datname = current_database() AND usename = 'medbill_ai_local'"""
            )
            return super().complete(*args)

    case = db.add_case(unsure)
    with pytest.raises(psycopg.OperationalError):
        make_worker(db, Disconnecting(), unsure).run_waiting()
    assert db.state(case) == ("extracting", "running", 1)


def test_the_lease_is_renewed_for_each_document(db: Database, unsure: Path) -> None:
    left: list[float] = []

    class Slow(ColumnModel):
        def complete(self, *args: Any) -> str:
            left.append(
                db.one("SELECT extract(epoch FROM lease_expires_at - now())::float FROM app.jobs")
            )
            db.run("UPDATE app.jobs SET lease_expires_at = now()")
            return super().complete(*args)

    db.add_case(unsure)
    make_worker(db, Slow(), unsure).run_waiting()
    assert len(left) == 2 and min(left) > 290


def test_a_retry_by_the_user_tells_each_step_again(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = db.add_case()

    def refuse(*args: object) -> None:
        raise pipeline.CaseFailed("No table.")

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "read_document", refuse)
        make_worker(db).run_waiting()
    user_retries(db, case)
    make_worker(db).run_waiting()
    events = db.events(case)
    assert events[:3] == [worker.READING.message, "No table.", worker.READING.message]


def test_a_job_another_worker_is_claiming_is_not_asked_for_in_a_tight_loop(db: Database) -> None:
    db.add_case()
    with holding(db, "SELECT FROM app.jobs FOR UPDATE"):
        assert make_worker(db).run_waiting() == 1


class Crash(BaseException):
    """The process stops. Nothing in the service may catch it."""


def crash_before(monkeypatch: pytest.MonkeyPatch, number: int) -> Callable[[], bool]:
    """End the worker's connection before its statement `number`. Returns whether it did."""
    execute = psycopg.Connection.execute
    seen = 0

    def counted(self: Any, *args: Any, **options: Any) -> Any:
        nonlocal seen
        if self.info.user == "medbill_ai_local":
            seen += 1
            if seen == number:
                self.close()
                raise Crash
        return execute(self, *args, **options)

    monkeypatch.setattr(psycopg.Connection, "execute", counted)
    return lambda: seen >= number


def add_confirmed(db: Database, samples: Path) -> uuid.UUID:
    """A case whose values the user confirmed."""
    case = db.add_case(samples)
    make_worker(db, ColumnModel(), samples).run_waiting()
    db.run("DELETE FROM app.audits WHERE case_id = %s", case)
    db.run("DELETE FROM app.case_events WHERE case_id = %s", case)
    db.run("UPDATE app.cases SET status = 'checking' WHERE id = %s", case)
    db.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, 'check')", case)
    return case


def add_unsure(db: Database, samples: Path) -> uuid.UUID:
    return db.add_case(samples)


REFUSED = ProviderError("no")
CRASHES: dict[
    str, tuple[Callable[[Database, Path], uuid.UUID], Callable[[], ColumnModel | None], str]
] = {
    "extract": (add_unsure, ColumnModel, "ready"),
    "no model": (add_unsure, lambda: None, "needs_review"),
    "model error": (add_unsure, lambda: ColumnModel(*[REFUSED] * 4), "failed"),
    "check": (add_confirmed, lambda: None, "ready"),
}


@pytest.mark.parametrize("scenario", CRASHES)
def test_a_crash_before_any_statement_changes_nothing_in_the_end(
    db: Database, unsure: Path, scenario: str
) -> None:
    add, new_model, status = CRASHES[scenario]
    undisturbed = add(db, unsure)
    make_worker(db, new_model(), unsure).run_waiting()
    expected = db.results(undisturbed)
    assert json.loads(expected)[0] == status

    number = crashes = 0
    while True:
        number += 1
        case, model = add(db, unsure), new_model()
        with pytest.MonkeyPatch.context() as patch:
            crashed = crash_before(patch, number)
            try:
                make_worker(db, model, unsure).run_waiting()
            except Crash:
                crashes += 1
            if not crashed():
                break
        db.sweep()
        db.skip_delay()
        make_worker(db, model, unsure).run_waiting()
        assert db.results(case) == expected, f"after a crash before statement {number}"
        assert model is None or len(model.asked) <= 3
    assert crashes == number - 1 > 10


def test_a_wake_runs_waiting_jobs_and_later_ones(db: Database) -> None:
    first, work = db.add_case(), make_worker(db)
    work.wake()
    until(lambda: db.state(first)[0] == "ready")
    second = db.add_case()
    work.wake()
    until(lambda: db.state(second)[0] == "ready")
    until(lambda: not work._running)


def test_a_wake_while_working_leads_to_another_look(db: Database) -> None:
    looks: list[int] = []
    work = make_worker(db)

    def look() -> None:
        looks.append(1)
        if len(looks) == 1:
            work.wake()

    work.run_waiting = look  # type: ignore[method-assign]
    work.wake()
    until(lambda: not work._running)
    assert len(looks) == 2


def test_a_job_put_back_is_picked_up_without_another_wake(
    db: Database, unsure: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case, work = db.add_case(unsure), make_worker(db, ColumnModel(BUSY), unsure)
    run = work.run_waiting

    def run_and_skip_the_delay() -> float | None:
        wait = run()
        db.skip_delay()
        return wait and 0.01

    monkeypatch.setattr(work, "run_waiting", run_and_skip_the_delay)
    work.wake()
    until(lambda: db.state(case) == ("ready", "done", 2))


def test_a_wake_during_a_retry_delay_is_answered_at_once(db: Database, unsure: Path) -> None:
    first, work = db.add_case(unsure), make_worker(db, ColumnModel(BUSY), unsure)
    work.wake()
    until(lambda: db.state(first)[1] == "queued" and bool(work._changed._waiters))  # type: ignore[attr-defined]
    second = db.add_case(unsure)
    work.wake()
    until(lambda: db.state(second)[0] == "ready", seconds=20)  # The delay is a minute.


def test_the_log_says_whether_the_database_can_be_used(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    make_worker(db).check_database()
    assert "database ready" in caplog.text
    work = make_worker(db)
    work._database_url = "postgres://u:MARKER@127.0.0.1:1/none"
    work.check_database()
    assert "database not usable error=OperationalError" in caplog.text
    assert "MARKER" not in caplog.text and "127.0.0.1" not in caplog.text


def test_an_unreachable_database_ends_the_run_and_a_later_wake_works(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    case, work = db.add_case(), make_worker(db)
    url, work._database_url = work._database_url, "postgres://u:MARKER@127.0.0.1:1/none"
    work.wake()
    until(lambda: not work._running)
    assert "worker stopped error=OperationalError" in caplog.text
    assert "MARKER" not in caplog.text
    work._database_url = url
    work.wake()
    until(lambda: db.state(case)[0] == "ready")
