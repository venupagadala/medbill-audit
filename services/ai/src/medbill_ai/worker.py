"""Take waiting jobs one at a time and carry each from documents to findings."""

import hashlib
import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from medbill_contracts.models import AuditResult, CaseStatus, DocumentKind, Status2

from medbill_ai import pipeline
from medbill_ai.columns import TableText
from medbill_ai.jobs import MAX_ATTEMPTS, Document, Event, Job, JobLost, Queue, connect
from medbill_ai.pdf import ReaderKilled
from medbill_ai.pipeline import CaseFailed, Reading
from medbill_ai.provider import Provider, ProviderError

log = logging.getLogger(__name__)

READING = Event("status", "We are reading your documents.")
CHECKING = Event("status", "We are checking your bill for possible errors.")
NOT_ITEMIZED = Event(
    "status",
    "This bill does not list each charge, so it cannot be checked. "
    "You can ask the hospital for an itemized bill.",
)
NEEDS_REVIEW = Event(
    "status", "Some details were hard to read. Please confirm them so that we can check your bill."
)
EOB_UNREADABLE = Event(
    "step", "We could not read your insurance statement. We can still check your bill."
)
TRY_LATER = Event("step", "This is taking longer than usual. We will try again in a few minutes.")
LIMIT_REACHED = (
    "Your documents need an extra reading step, and we have reached today's limit for it. "
    "The count starts again at midnight UTC, so please try again tomorrow."
)
STILL_BUSY = (
    "A service that we need to read your documents is not available right now. "
    "This does not mean that anything is wrong with them. Please try again later."
)
MODEL_FAILED = (
    "A service that we need to read your documents did not work. "
    "This is a problem on our side, not with your documents. Please try again later."
)
READER_KILLED = (
    "Reading this bill was cut short before it finished. The file may be fine, "
    "so please try again later."
)
NOT_STORABLE = "This bill holds characters that we cannot save."
OUR_FAULT = "Something went wrong on our side. Please try again later."


@dataclass(frozen=True)
class _Limited:
    """A provider that counts each call against the daily limit before making it."""

    provider: Provider
    queue: Queue
    daily_limit: int

    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        if not self.queue.count_model_call(self.daily_limit):
            raise CaseFailed(LIMIT_REACHED)
        return self.provider.complete(instructions, document, schema)


def _count(number: int, noun: str) -> str:
    return f"{number or 'no'} {noun}{'' if number == 1 else 's'}"


def _read_event(kind: DocumentKind, reading: Reading) -> Event:
    if kind is DocumentKind.bill:
        return Event(
            "step", f"We read your bill and found {_count(len(reading.data.lines), 'charge')}."
        )
    if pipeline.is_unreadable(reading):
        return EOB_UNREADABLE
    return Event("step", "We read your insurance statement.")


def _result_event(audit: AuditResult) -> Event:
    found = _count(len(audit.findings), "possible error")
    message = f"We finished checking your bill and found {found}."
    if any(run.status is not Status2.completed for run in audit.checks):
        message += " Some checks could not run or could not compare everything."
    return Event("status", message)


class Worker:
    """Works in one background thread, which ends when no job is waiting."""

    def __init__(
        self,
        database_url: str,
        samples: Path,
        provider: Provider | None,
        model: str | None,
        daily_limit: int,
    ) -> None:
        """Without a provider, columns that only a model could name stay unclear."""
        self._database_url = database_url
        self._samples = samples.resolve()
        self._provider = provider
        self._model = model
        self._daily_limit = daily_limit
        self._changed = threading.Condition()
        self._running = self._woken = False

    def wake(self) -> None:
        """Look for work in the background. Returns at once."""
        with self._changed:
            self._woken = True
            self._changed.notify()
            if not self._running:
                self._running = True
                # A daemon, so that stopping the service does not wait. The lease covers its job.
                threading.Thread(target=self._work_until_idle, daemon=True).start()

    def _work_until_idle(self) -> None:
        while True:
            with self._changed:
                self._woken = False
            wait = None
            try:
                wait = self.run_waiting()
            except Exception as error:  # Nothing is lost: the sweep recovers the job and wakes us.
                log.error("worker stopped error=%s", _name(error))
            with self._changed:
                if self._woken:  # Perhaps for a job added after the last look.
                    continue
                if wait is None:
                    self._running = False
                    return
                self._changed.wait(wait)

    def run_waiting(self) -> float | None:
        """Run every job that is due. Returns the seconds until the next one, if any."""
        with connect(self._database_url) as queue:
            while job := queue.claim():
                self._run(queue, job)
            seconds = queue.seconds_until_next()
        # A job that is due but held by another worker is still here. Do not spin on it.
        return None if seconds is None else max(seconds, 1)

    def log_model(self) -> None:
        if self._provider:
            log.info("model set name=%s", self._model)
        else:
            log.warning("no model is set, so columns that code cannot name stay unclear")

    def check_database(self) -> None:
        """Say in the log whether the database can be used. Raises WrongRole."""
        try:
            with connect(self._database_url):
                log.info("database ready")
        except psycopg.Error as error:  # It may only be paused, so a later wake tries again.
            log.error("database not usable error=%s", _name(error))

    def _run(self, queue: Queue, job: Job) -> None:
        try:
            outcome = self._attempt(queue, job)
        except JobLost:
            outcome = "lost"
        except psycopg.OperationalError as error:  # Not even the failure could be saved.
            if queue.closed:
                raise
            outcome = _name(error)  # The lease covers this job. The others can go on.
        log.info("job id=%s kind=%s attempt=%d outcome=%s", job.id, job.kind, job.attempt, outcome)

    def _attempt(self, queue: Queue, job: Job) -> str:
        """Process the job and record how it failed, if it did."""
        try:
            self._process(queue, job)
            return "done"
        except CaseFailed as error:
            outcome = "refused"
            queue.fail(job, str(error), outcome)
        except ProviderError as error:  # Nothing was saved for the document, so a retry asks again.
            outcome = str(error)  # Holds no bill text.
            if error.temporary:
                self._try_later(queue, job, STILL_BUSY, outcome)
            else:
                queue.fail(job, MODEL_FAILED, outcome)
        except ReaderKilled:
            outcome = "reader killed"
            self._try_later(queue, job, READER_KILLED, outcome)
        except psycopg.DataError as error:  # The same text would be refused again.
            outcome = _name(error)
            queue.fail(job, NOT_STORABLE, outcome)
        except JobLost:
            raise
        except Exception as error:
            outcome = _name(error)
            self._try_later(queue, job, OUR_FAULT, outcome)
        return outcome

    def _try_later(self, queue: Queue, job: Job, reason: str, error: str) -> None:
        if job.attempt < MAX_ATTEMPTS:
            queue.put_back(job, TRY_LATER, error)
        else:
            queue.fail(job, reason, error)

    def _process(self, queue: Queue, job: Job) -> None:
        if job.kind == "extract":
            readings = self._read(queue, job)
            status = pipeline.status_after_reading(readings)
            if status is not CaseStatus.checking:
                event = NEEDS_REVIEW if status is CaseStatus.needs_review else NOT_ITEMIZED
                queue.finish(job, status, event)
                return
        else:
            readings = queue.readings(job)
        queue.start_checking(job, CHECKING)
        audit = pipeline.check(readings)
        queue.finish(job, CaseStatus.ready, _result_event(audit), audit)

    def _read(self, queue: Queue, job: Job) -> dict[DocumentKind, Reading]:
        """Read each document that an earlier attempt did not."""
        queue.start_reading(job, READING)
        provider = self._provider and _Limited(self._provider, queue, self._daily_limit)
        documents = {document.kind: document for document in queue.documents(job)}

        def save(kind: DocumentKind, reading: Reading) -> None:
            model = self._model if reading.model_used else None
            queue.save_reading(job, kind, reading, model, _read_event(kind, reading))

        def read(kind: DocumentKind) -> Reading:
            queue.renew(job)
            try:
                reading = pipeline.read_document(kind, self._load(documents[kind]), provider)
            except ReaderKilled:
                if kind is DocumentKind.bill or job.attempt < MAX_ATTEMPTS:
                    raise
                reading = pipeline.unread_statement("The statement could not be read")
            try:
                save(kind, reading)
            except psycopg.DataError:  # It holds text that Postgres cannot store.
                if kind is DocumentKind.bill:
                    raise
                reading = pipeline.unread_statement("The statement holds unusual characters")
                save(kind, reading)
            return reading

        return pipeline.read_all(documents, read, queue.reusable_readings(job, self._model))

    def _load(self, document: Document) -> bytes:
        path = (self._samples / document.path).resolve()
        if not path.is_relative_to(self._samples):
            raise ValueError("A document is outside the samples directory")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != document.sha256:
            raise ValueError("A document is not the one the case was made from")
        return data


def _name(error: Exception) -> str:
    """What may be logged: messages can quote stored values or the database address."""
    code = getattr(error, "sqlstate", None)
    return f"{type(error).__name__} {code}" if code else type(error).__name__
