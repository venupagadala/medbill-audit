"""Jobs, results and events in Postgres.

Every lock follows the rule in docs/architecture/03-system-parts.md: `claim` and
`renew` touch only the job, and `_writing` locks the case before the job.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
from medbill_contracts.models import (
    AuditResult,
    Bill,
    CaseStatus,
    DocumentKind,
    Eob,
    UnclearField,
)
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from medbill_ai.audit import RULES_VERSION
from medbill_ai.pipeline import PIPELINE_VERSION, PROMPT_VERSION, Reading

MAX_ATTEMPTS = 3  # The API's sweep gives up after the same number.
# Longer than one document can take: a minute to parse it and a minute for the model.
LEASE = timedelta(minutes=5)
STATEMENT_TIMEOUT = "10s"
CONNECT_TIMEOUT_SECONDS = 15

_WAITING = "status = 'queued' AND kind IN ('extract', 'check') AND attempts < %(max)s"
# When a waiting job may be claimed. updated_at is when it was put back in the
# queue, by the worker or by the sweep.
_DUE = """CASE attempts WHEN 0 THEN created_at
    WHEN 1 THEN updated_at + interval '1 minute' ELSE updated_at + interval '5 minutes' END"""


class JobLost(Exception):
    """The job was deleted, failed by the sweep or taken over. Nothing may be written."""


class WrongRole(Exception):
    """The database role may do more than this service should."""


# Every role the login can use, directly or through another. A superuser can use all of them.
_MEMBERSHIPS = """SELECT array_agg(rolname::text) FROM pg_roles
    WHERE rolname <> session_user AND pg_has_role(session_user, oid, 'MEMBER')"""
_MAY_DO_TOO_MUCH = """SELECT
    has_any_column_privilege('app.sessions', 'SELECT, REFERENCES') OR bool_or(
        has_any_column_privilege(name, 'INSERT, UPDATE')
        OR has_table_privilege(name, 'DELETE, TRUNCATE'))
    FROM unnest(ARRAY['app.sessions', 'app.approvals', 'app.audit_log']) AS name"""


@dataclass(frozen=True)
class Job:
    id: UUID
    case_id: UUID
    kind: str
    attempt: int
    created_at: datetime


@dataclass(frozen=True)
class Document:
    kind: DocumentKind
    path: str
    sha256: str


@dataclass(frozen=True)
class Event:
    type: str
    message: str


@contextmanager
def connect(url: str) -> Iterator["Queue"]:
    with psycopg.connect(
        url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        # Set with a statement: a session pooler may not pass on a startup parameter.
        connection.execute("SELECT set_config('statement_timeout', %s, false)", [STATEMENT_TIMEOUT])
        if connection.execute(_MEMBERSHIPS).fetchone() != (["medbill_ai"],) or connection.execute(
            _MAY_DO_TOO_MUCH
        ).fetchone() != (False,):
            raise WrongRole
        yield Queue(connection)


def _json(value: BaseModel) -> dict[str, Any]:
    return value.model_dump(mode="json", exclude_none=True)


class Queue:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    @property
    def closed(self) -> bool:
        """Whether the connection was lost. A cancelled or deadlocked statement leaves it open."""
        return self._connection.closed

    def claim(self) -> Job | None:
        row = self._connection.execute(
            f"""UPDATE app.jobs SET status = 'running', attempts = attempts + 1,
                lease_expires_at = now() + %(lease)s, updated_at = now()
            WHERE id = (SELECT id FROM app.jobs WHERE {_WAITING} AND {_DUE} <= now()
                ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING id, case_id, kind, attempts, created_at""",  # noqa: S608
            {"lease": LEASE, "max": MAX_ATTEMPTS},
        ).fetchone()
        return Job(*row) if row else None

    def seconds_until_next(self) -> float | None:
        """None when no job is waiting."""
        row = self._connection.execute(
            f"SELECT extract(epoch FROM min({_DUE}) - now()) FROM app.jobs WHERE {_WAITING}",  # noqa: S608
            {"max": MAX_ATTEMPTS},
        ).fetchone()
        return float(row[0]) if row and row[0] is not None else None

    def renew(self, job: Job) -> None:
        renewed = self._connection.execute(
            """UPDATE app.jobs SET lease_expires_at = now() + %s, updated_at = now()
            WHERE id = %s AND status = 'running' AND attempts = %s""",
            [LEASE, job.id, job.attempt],
        )
        if renewed.rowcount == 0:
            raise JobLost

    @contextmanager
    def _writing(self, job: Job) -> Iterator[None]:
        """A transaction that holds the case and then the job, if the job is still ours."""
        with self._connection.transaction():
            case = self._connection.execute(
                "SELECT FROM app.cases WHERE id = %s FOR NO KEY UPDATE", [job.case_id]
            )
            if case.rowcount == 0:
                raise JobLost
            ours = self._connection.execute(
                """SELECT FROM app.jobs WHERE id = %s AND status = 'running' AND attempts = %s
                FOR UPDATE""",
                [job.id, job.attempt],
            )
            if ours.rowcount == 0:
                raise JobLost
            yield

    def _tell(self, job: Job, event: Event) -> None:
        """Add an event, unless an earlier attempt at this job already did."""
        self._connection.execute(
            """INSERT INTO app.case_events (case_id, type, message)
            SELECT %(case)s, %(type)s, %(message)s WHERE NOT EXISTS (
                SELECT FROM app.case_events
                WHERE case_id = %(case)s AND message = %(message)s AND created_at >= %(since)s)""",
            {
                "case": job.case_id,
                "type": event.type,
                "message": event.message,
                "since": job.created_at,
            },
        )

    def _set_status(self, job: Job, status: CaseStatus, reason: str | None = None) -> None:
        self._connection.execute(
            """UPDATE app.cases SET status = %s, failure_reason = %s, updated_at = now()
            WHERE id = %s""",
            [status, reason, job.case_id],
        )

    def _release(self, job: Job, status: str, error: str | None = None) -> None:
        self._connection.execute(
            """UPDATE app.jobs SET status = %s, lease_expires_at = NULL, last_error = %s,
                updated_at = now() WHERE id = %s""",
            [status, error, job.id],
        )

    def start_reading(self, job: Job, event: Event) -> None:
        with self._writing(job):
            # On a later attempt the case may already be past this status.
            self._connection.execute(
                """UPDATE app.cases SET status = 'extracting', updated_at = now()
                WHERE id = %s AND status = 'queued'""",
                [job.case_id],
            )
            self._tell(job, event)

    def start_checking(self, job: Job, event: Event) -> None:
        with self._writing(job):
            self._set_status(job, CaseStatus.checking)
            self._tell(job, event)

    def documents(self, job: Job) -> list[Document]:
        """The case's documents, the bill first."""
        rows = self._connection.execute(
            """SELECT kind, storage_path, content_sha256 FROM app.documents
            WHERE case_id = %s ORDER BY kind""",
            [job.case_id],
        )
        return [Document(DocumentKind(kind), path, sha256) for kind, path, sha256 in rows]

    def readings(self, job: Job) -> dict[DocumentKind, Reading]:
        """What is saved for the case, by any version and with the user's corrections."""
        rows = self._connection.execute(
            """SELECT kind, data, unclear_fields, model_version IS NOT NULL FROM app.extractions
            WHERE case_id = %s ORDER BY kind""",
            [job.case_id],
        )
        return {
            DocumentKind(kind): Reading(
                Bill.model_validate(data) if kind == "bill" else Eob.model_validate(data),
                [UnclearField.model_validate(field) for field in unclear],
                model_used,
            )
            for kind, data, unclear, model_used in rows
        }

    def reusable_readings(self, job: Job, model: str | None) -> dict[DocumentKind, Reading]:
        """What this version read with `model`. Without one, all of it: nothing better is coming."""
        current = self._connection.execute(
            """SELECT kind FROM app.extractions
            WHERE case_id = %(case)s AND pipeline_version = %(pipeline)s
                AND (%(model)s::text IS NULL
                    OR (model_version = %(model)s AND prompt_version = %(prompt)s))""",
            {
                "case": job.case_id,
                "pipeline": PIPELINE_VERSION,
                "model": model,
                "prompt": PROMPT_VERSION,
            },
        ).fetchall()
        kinds = {DocumentKind(kind) for (kind,) in current}
        return {kind: saved for kind, saved in self.readings(job).items() if kind in kinds}

    def save_reading(
        self, job: Job, kind: DocumentKind, reading: Reading, model: str | None, event: Event
    ) -> None:
        """`model` is None when no model was asked."""
        with self._writing(job):
            self._connection.execute(
                """INSERT INTO app.extractions (case_id, kind, data, unclear_fields,
                    pipeline_version, model_version, prompt_version)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (case_id, kind) DO UPDATE SET data = EXCLUDED.data,
                    unclear_fields = EXCLUDED.unclear_fields,
                    pipeline_version = EXCLUDED.pipeline_version,
                    model_version = EXCLUDED.model_version,
                    prompt_version = EXCLUDED.prompt_version, created_at = now()""",
                [
                    job.case_id,
                    kind,
                    Jsonb(_json(reading.data)),
                    Jsonb([_json(field) for field in reading.unclear]),
                    PIPELINE_VERSION,
                    model,
                    PROMPT_VERSION if model else None,
                ],
            )
            self._tell(job, event)

    def finish(
        self, job: Job, status: CaseStatus, event: Event, audit: AuditResult | None = None
    ) -> None:
        with self._writing(job):
            if audit:
                self._connection.execute(
                    """INSERT INTO app.audits (case_id, data, rules_version) VALUES (%s, %s, %s)
                    ON CONFLICT (case_id) DO UPDATE SET data = EXCLUDED.data,
                        rules_version = EXCLUDED.rules_version, created_at = now()""",
                    [job.case_id, Jsonb(_json(audit)), RULES_VERSION],
                )
            self._set_status(job, status)
            self._tell(job, event)
            self._release(job, "done")

    def fail(self, job: Job, reason: str, error: str) -> None:
        """`reason` is for the user, `error` for the operator. Neither holds bill text."""
        with self._writing(job):
            self._set_status(job, CaseStatus.failed, reason)
            self._tell(job, Event("error", reason))
            self._release(job, "failed", error)

    def put_back(self, job: Job, event: Event, error: str) -> None:
        """Leave the job for a later attempt."""
        with self._writing(job):
            self._tell(job, event)
            self._release(job, "queued", error)

    def count_model_call(self, limit: int) -> bool:
        """Count one more call today, or return False when the limit is reached."""
        counted = self._connection.execute(
            """INSERT INTO app.model_calls AS today (day, calls)
            VALUES ((now() AT TIME ZONE 'UTC')::date, 1)
            ON CONFLICT (day) DO UPDATE SET calls = today.calls + 1 WHERE today.calls < %s""",
            [limit],
        )
        return counted.rowcount == 1
