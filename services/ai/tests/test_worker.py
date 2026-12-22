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
from ai_fakes import SUMMARY, SampleModel
from database import SAMPLES, Database, until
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
    db: Database, model: Provider, samples: Path = SAMPLES, limit: int = LIMIT
) -> Worker:
    return Worker(db.url, samples, model, "fake-model", limit)


def unclear_model() -> SampleModel:
    model = SampleModel()
    reply = json.loads(model.replies["bill"])
    reply["lines"][0]["charge"] = "$999.00"
    model.replies["bill"] = json.dumps(reply)
    return model


def folder(tmp_path: Path, bill: bytes, eob: bytes | None = None) -> Path:
    (tmp_path / "er-001").mkdir()
    (tmp_path / "er-001/bill.pdf").write_bytes(bill)
    if eob:
        (tmp_path / "er-001/eob.pdf").write_bytes(eob)
    return tmp_path


def saved(db: Database, case: uuid.UUID, table: str) -> Any:
    return db.one(f"SELECT data FROM app.{table} WHERE case_id = %s", case)  # noqa: S608


def test_an_extract_job_goes_from_documents_to_findings(db: Database) -> None:
    case, model = db.add_case(), SampleModel()
    assert make_worker(db, model).run_waiting() is None

    assert db.state(case) == ("ready", "done", 1)
    assert model.asked == ["bill", "eob"]
    assert db.all(
        """SELECT kind, jsonb_array_length(data->'lines') > 0, pipeline_version, model_version,
            prompt_version FROM app.extractions ORDER BY kind"""
    ) == [
        ("bill", True, PIPELINE_VERSION, "fake-model", PROMPT_VERSION),
        ("eob", True, PIPELINE_VERSION, "fake-model", PROMPT_VERSION),
    ]
    audit = saved(db, case, "audits")
    assert [run["check"] for run in audit["checks"]] == [
        "duplicate_charge",
        "eob_mismatch",
        "high_price",
        "code_conflict",
    ]
    assert all(run["status"] == "completed" or run["reason"] for run in audit["checks"])
    assert ["bill-6", "bill-7"] in [finding["lineIds"] for finding in audit["findings"]]
    assert db.one("SELECT rules_version FROM app.audits") == RULES_VERSION


def test_each_step_tells_the_user_what_happened_without_bill_text(db: Database) -> None:
    case = db.add_case()
    make_worker(db, SampleModel()).run_waiting()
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


def test_an_unclear_value_waits_for_the_user(db: Database) -> None:
    case = db.add_case()
    make_worker(db, unclear_model()).run_waiting()
    assert db.state(case) == ("needs_review", "done", 1)
    fields = db.one("SELECT unclear_fields FROM app.extractions WHERE kind = 'bill'")
    assert "/bill/lines/0/chargeCents" in [field["path"] for field in fields]
    assert db.events(case)[-1] == worker.NEEDS_REVIEW.message
    assert db.all("SELECT FROM app.audits") == []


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


def test_a_bill_without_line_items_is_not_itemized(db: Database, tmp_path: Path) -> None:
    samples = folder(tmp_path, SUMMARY, (SAMPLES / "er-001/eob.pdf").read_bytes())
    case, model = db.add_case(samples), SampleModel()
    model.replies["bill"] = '{"lines": [], "totals": {}}'
    make_worker(db, model, samples).run_waiting()
    assert db.state(case) == ("not_itemized", "done", 1)
    assert model.asked == ["bill"]  # The statement would not be used.
    assert db.events(case)[-1] == worker.NOT_ITEMIZED.message


@pytest.mark.parametrize("statement", [b"not a PDF", "bad reply"])
def test_an_unreadable_statement_does_not_stop_the_checks(
    db: Database, tmp_path: Path, statement: bytes | str
) -> None:
    good = (SAMPLES / "er-001/eob.pdf").read_bytes()
    samples = folder(
        tmp_path,
        (SAMPLES / "er-001/bill.pdf").read_bytes(),
        statement if isinstance(statement, bytes) else good,
    )
    case, model = db.add_case(samples), SampleModel()
    model.replies["eob"] = "not JSON"
    make_worker(db, model, samples).run_waiting()
    assert db.state(case)[0] == "ready"
    assert worker.EOB_UNREADABLE.message in db.events(case)
    checks = {run["check"]: run for run in saved(db, case, "audits")["checks"]}
    assert checks["eob_mismatch"]["status"] == "not_run"


@pytest.mark.parametrize(
    ("bill", "reply", "reason"),
    [
        (b"not a PDF", None, "could not be read as a PDF"),
        (None, "not JSON", "could not make out the table"),
        (None, '{"lines": [], "totals": {}}', "could not make out the table"),
    ],
)
def test_an_unreadable_bill_fails_at_once_with_the_reason(
    db: Database, tmp_path: Path, bill: bytes | None, reply: str | None, reason: str
) -> None:
    samples = folder(tmp_path, bill or (SAMPLES / "er-001/bill.pdf").read_bytes())
    case, model = db.add_case(samples), SampleModel()
    model.replies["bill"] = reply or model.replies["bill"]
    make_worker(db, model, samples).run_waiting()
    assert db.state(case) == ("failed", "failed", 1)
    shown = db.one("SELECT failure_reason FROM app.cases")
    assert reason in shown
    assert db.events(case)[-1] == shown


def test_a_check_job_uses_what_the_user_confirmed(db: Database) -> None:
    case = db.add_case()
    make_worker(db, unclear_model()).run_waiting()
    # What the API does when the user confirms.
    db.run(
        """UPDATE app.extractions SET unclear_fields = '[]',
            data = jsonb_set(data, '{lines,0,chargeCents}', '117000') WHERE kind = 'bill'"""
    )
    db.run("UPDATE app.cases SET status = 'checking'")
    db.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, 'check')", case)
    model = SampleModel()
    make_worker(db, model).run_waiting()
    assert db.state(case) == ("ready", "done", 1)
    assert model.asked == []
    assert saved(db, case, "audits")["checks"][0]["status"] == "completed"
    assert (
        db.one("SELECT data->'lines'->0->'chargeCents' FROM app.extractions WHERE kind = 'bill'")
        == 117000
    )


def test_a_temporary_model_error_is_tried_again_later(db: Database) -> None:
    case, model = db.add_case(), SampleModel(BUSY, BUSY)
    work = make_worker(db, model)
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


def test_a_model_that_stays_busy_fails_the_third_attempt(db: Database) -> None:
    case, model = db.add_case(), SampleModel(BUSY, BUSY, BUSY)
    for _ in range(3):
        make_worker(db, model).run_waiting()
        db.skip_delay()
    assert db.state(case) == ("failed", "failed", 3)
    assert db.one("SELECT failure_reason FROM app.cases") == worker.STILL_BUSY


def test_a_permanent_model_error_fails_at_once(db: Database) -> None:
    case = db.add_case()
    make_worker(db, SampleModel(ProviderError("Gemini returned HTTP 400"))).run_waiting()
    assert db.state(case) == ("failed", "failed", 1)
    assert db.one("SELECT failure_reason FROM app.cases") == worker.NO_USABLE_ANSWER


def test_a_later_attempt_does_not_read_the_bill_again(db: Database) -> None:
    case, model = db.add_case(), FailingAtTheStatement(BUSY)
    make_worker(db, model).run_waiting()
    assert db.state(case) == ("extracting", "queued", 1)
    db.skip_delay()
    make_worker(db, model).run_waiting()
    assert model.asked == ["bill", "eob", "eob"]
    assert db.state(case)[0] == "ready"


def test_a_reading_by_another_version_is_not_reused(db: Database) -> None:
    case = db.add_case()
    make_worker(db, SampleModel()).run_waiting()
    for column in ("pipeline_version", "model_version", "prompt_version"):
        db.run(f"UPDATE app.extractions SET {column} = 'old' WHERE kind = 'bill'")  # noqa: S608
        db.run("UPDATE app.jobs SET status = 'queued', attempts = 0")
        model = SampleModel()
        make_worker(db, model).run_waiting()
        assert model.asked == ["bill"], column
        assert db.state(case) == ("ready", "done", 1)


def test_the_daily_limit_fails_the_case_with_a_reason(db: Database) -> None:
    case, model = db.add_case(), SampleModel()
    make_worker(db, model, limit=1).run_waiting()
    assert model.asked == ["bill"]
    assert db.state(case) == ("failed", "failed", 1)
    assert db.one("SELECT failure_reason FROM app.cases") == worker.LIMIT_REACHED


def test_an_unexpected_error_is_retried_and_leaks_nothing(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    case, model = db.add_case(), SampleModel(*[ValueError("MARKER") for _ in range(3)])
    for _ in range(3):
        make_worker(db, model).run_waiting()
        db.skip_delay()
    assert db.state(case) == ("failed", "failed", 3)
    assert db.one("SELECT failure_reason FROM app.cases") == worker.OUR_FAULT
    everything = caplog.text + str(db.all("SELECT * FROM app.jobs, app.cases, app.case_events"))
    assert "ValueError" in caplog.text
    for text in ("MARKER", "Example Valley", "DEMO-", "password"):
        assert text not in everything


OUTSIDE = "../../pyproject.toml"


@pytest.mark.parametrize(
    ("path", "content"),
    [(OUTSIDE, (SAMPLES / OUTSIDE).read_bytes()), ("er-001/bill.pdf", b"another file")],
    ids=["outside the directory", "changed since the case was made"],
)
def test_only_the_case_s_own_files_are_read(db: Database, path: str, content: bytes) -> None:
    case, model = db.add_case(), SampleModel()
    sha256 = hashlib.sha256(content).hexdigest()
    db.run("UPDATE app.documents SET storage_path = %s, content_sha256 = %s", path, sha256)
    make_worker(db, model).run_waiting()
    assert model.asked == []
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
    case, work = db.add_case(), make_worker(db, SampleModel())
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
    make_worker(db, SampleModel()).run_waiting()
    assert db.state(case) == ("extracting", "queued", 1)


def test_a_bill_whose_reader_is_always_killed_fails_with_a_true_reason(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    kill_readers(monkeypatch, 1, 3)
    case, work = db.add_case(), make_worker(db, SampleModel())
    for _ in range(3):
        work.run_waiting()
        db.skip_delay()
    assert db.state(case) == ("failed", "failed", 3)
    assert db.one("SELECT failure_reason FROM app.cases") == worker.READER_KILLED


def test_a_statement_whose_reader_is_always_killed_is_left_out(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    kill_readers(monkeypatch, 2, 4)  # The bill is read once, by the first child.
    case, work = db.add_case(), make_worker(db, SampleModel())
    for _ in range(3):
        work.run_waiting()
        db.skip_delay()
    assert db.state(case) == ("ready", "done", 3)
    assert worker.EOB_UNREADABLE.message in db.events(case)


class FailingAtTheStatement(SampleModel):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    def complete(self, *args: Any) -> str:
        if self.asked == ["bill"]:
            self.errors = [self.error]
        return super().complete(*args)


def test_a_permanent_model_error_on_the_statement_leaves_it_out(db: Database) -> None:
    case = db.add_case()
    make_worker(db, FailingAtTheStatement(ProviderError("Gemini returned HTTP 400"))).run_waiting()
    assert db.state(case) == ("ready", "done", 1)
    assert worker.EOB_UNREADABLE.message in db.events(case)
    checks = {run["check"]: run for run in saved(db, case, "audits")["checks"]}
    assert checks["eob_mismatch"]["status"] == "not_run"


def test_a_cancelled_statement_does_not_hold_up_other_jobs(db: Database) -> None:
    first, second = db.add_case(), db.add_case()
    make_worker(db, SampleModel(psycopg.errors.QueryCanceled("MARKER"))).run_waiting()
    assert db.state(first) == ("extracting", "queued", 1)
    assert db.state(second) == ("ready", "done", 1)


def test_a_failure_that_cannot_be_saved_does_not_hold_up_other_jobs(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = db.add_case(), db.add_case()

    def deadlock(*args: object) -> None:
        raise psycopg.errors.DeadlockDetected

    monkeypatch.setattr(Queue, "put_back", deadlock)
    make_worker(db, SampleModel(BUSY)).run_waiting()
    assert db.state(first) == ("extracting", "running", 1)  # Left to the lease.
    assert db.state(second) == ("ready", "done", 1)


@pytest.mark.parametrize(
    ("broken", "status"), [(DocumentKind.bill, "failed"), (DocumentKind.eob, "ready")]
)
def test_text_that_postgres_cannot_store_is_not_tried_again(
    db: Database, monkeypatch: pytest.MonkeyPatch, broken: DocumentKind, status: str
) -> None:
    real_read = pipeline.read_document

    def read(kind: DocumentKind, pdf: bytes, provider: Provider) -> Reading:
        reading = real_read(kind, pdf, provider)
        if kind is broken:
            reading.data.provider = "a\0b"
        return reading

    monkeypatch.setattr(pipeline, "read_document", read)
    case, model = db.add_case(), SampleModel()
    make_worker(db, model).run_waiting()
    assert db.state(case)[::2] == (status, 1)
    if broken is DocumentKind.bill:
        assert db.one("SELECT failure_reason FROM app.cases") == worker.NOT_STORABLE
    else:
        assert worker.EOB_UNREADABLE.message in db.events(case)
        assert saved(db, case, "audits")["checks"][1]["status"] == "not_run"


def test_a_lost_connection_ends_the_run_and_the_lease_covers_the_job(db: Database) -> None:
    class Disconnecting(SampleModel):
        def complete(self, *args: Any) -> str:
            db.run(
                """SELECT pg_terminate_backend(pid) FROM pg_stat_activity
                WHERE datname = current_database() AND usename = 'medbill_ai_local'"""
            )
            return super().complete(*args)

    case = db.add_case()
    with pytest.raises(psycopg.OperationalError):
        make_worker(db, Disconnecting()).run_waiting()
    assert db.state(case) == ("extracting", "running", 1)


def test_the_lease_is_renewed_for_each_document(db: Database) -> None:
    left: list[float] = []

    class Slow(SampleModel):
        def complete(self, *args: Any) -> str:
            left.append(
                db.one("SELECT extract(epoch FROM lease_expires_at - now())::float FROM app.jobs")
            )
            db.run("UPDATE app.jobs SET lease_expires_at = now()")
            return super().complete(*args)

    db.add_case()
    make_worker(db, Slow()).run_waiting()
    assert len(left) == 2 and min(left) > 290


def test_a_retry_by_the_user_tells_each_step_again(db: Database) -> None:
    case = db.add_case()
    make_worker(db, SampleModel(ProviderError("no"))).run_waiting()
    # What the API does when the user asks to try again.
    db.run("UPDATE app.cases SET status = 'queued', failure_reason = NULL")
    db.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, 'extract')", case)
    make_worker(db, SampleModel()).run_waiting()
    events = db.events(case)
    assert events[:3] == [worker.READING.message, worker.NO_USABLE_ANSWER, worker.READING.message]


def test_a_job_another_worker_is_claiming_is_not_asked_for_in_a_tight_loop(db: Database) -> None:
    db.add_case()
    with holding(db, "SELECT FROM app.jobs FOR UPDATE"):
        assert make_worker(db, SampleModel()).run_waiting() == 1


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


def add_confirmed(db: Database) -> uuid.UUID:
    """A case whose values the user confirmed."""
    case = db.add_case()
    make_worker(db, SampleModel()).run_waiting()
    db.run("DELETE FROM app.audits WHERE case_id = %s", case)
    db.run("DELETE FROM app.case_events WHERE case_id = %s", case)
    db.run("UPDATE app.cases SET status = 'checking' WHERE id = %s", case)
    db.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, 'check')", case)
    return case


CRASHES: dict[str, tuple[Callable[[Database], uuid.UUID], Callable[[], SampleModel], str]] = {
    "extract": (lambda db: db.add_case(), SampleModel, "ready"),
    "needs review": (lambda db: db.add_case(), unclear_model, "needs_review"),
    "check": (add_confirmed, SampleModel, "ready"),
    "model error": (
        lambda db: db.add_case(),
        lambda: SampleModel(ProviderError("no"), ProviderError("no")),
        "failed",
    ),
}


@pytest.mark.parametrize("scenario", CRASHES)
def test_a_crash_before_any_statement_changes_nothing_in_the_end(
    db: Database, scenario: str
) -> None:
    add, new_model, status = CRASHES[scenario]
    undisturbed = add(db)
    make_worker(db, new_model()).run_waiting()
    expected = db.results(undisturbed)
    assert json.loads(expected)[0] == status

    number = crashes = 0
    while True:
        number += 1
        case, model = add(db), new_model()
        with pytest.MonkeyPatch.context() as patch:
            crashed = crash_before(patch, number)
            try:
                make_worker(db, model).run_waiting()
            except Crash:
                crashes += 1
            if not crashed():
                break
        db.sweep()
        db.skip_delay()
        make_worker(db, model).run_waiting()
        assert db.results(case) == expected, f"after a crash before statement {number}"
        assert len(model.asked) <= 3
    assert crashes == number - 1 > 10


def test_a_wake_runs_waiting_jobs_and_later_ones(db: Database) -> None:
    first, work = db.add_case(), make_worker(db, SampleModel())
    work.wake()
    until(lambda: db.state(first)[0] == "ready")
    second = db.add_case()
    work.wake()
    until(lambda: db.state(second)[0] == "ready")
    until(lambda: not work._running)


def test_a_wake_while_working_leads_to_another_look(db: Database) -> None:
    looks: list[int] = []
    work = make_worker(db, SampleModel())

    def look() -> None:
        looks.append(1)
        if len(looks) == 1:
            work.wake()

    work.run_waiting = look  # type: ignore[method-assign]
    work.wake()
    until(lambda: not work._running)
    assert len(looks) == 2


def test_a_job_put_back_is_picked_up_without_another_wake(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    case, work = db.add_case(), make_worker(db, SampleModel(BUSY))
    run = work.run_waiting

    def run_and_skip_the_delay() -> float | None:
        wait = run()
        db.skip_delay()
        return wait and 0.01

    monkeypatch.setattr(work, "run_waiting", run_and_skip_the_delay)
    work.wake()
    until(lambda: db.state(case) == ("ready", "done", 2))


def test_a_wake_during_a_retry_delay_is_answered_at_once(db: Database) -> None:
    first, work = db.add_case(), make_worker(db, SampleModel(BUSY))
    work.wake()
    until(lambda: db.state(first)[1] == "queued" and bool(work._changed._waiters))  # type: ignore[attr-defined]
    second = db.add_case()
    work.wake()
    until(lambda: db.state(second)[0] == "ready", seconds=20)  # The delay is a minute.


def test_the_log_says_whether_the_database_can_be_used(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    make_worker(db, SampleModel()).check_database()
    assert "database ready" in caplog.text
    work = make_worker(db, SampleModel())
    work._database_url = "postgres://u:MARKER@127.0.0.1:1/none"
    work.check_database()
    assert "database not usable error=OperationalError" in caplog.text
    assert "MARKER" not in caplog.text and "127.0.0.1" not in caplog.text


def test_an_unreachable_database_ends_the_run_and_a_later_wake_works(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    case, work = db.add_case(), make_worker(db, SampleModel())
    url, work._database_url = work._database_url, "postgres://u:MARKER@127.0.0.1:1/none"
    work.wake()
    until(lambda: not work._running)
    assert "worker stopped error=OperationalError" in caplog.text
    assert "MARKER" not in caplog.text
    work._database_url = url
    work.wake()
    until(lambda: db.state(case)[0] == "ready")
