"""A migrated database for each test, reached the way the service reaches it.

The driver connects through its own C library, so the network block in conftest.py
does not apply to it.
"""

import hashlib
import json
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).parents[3]
SAMPLES = ROOT / "data/samples"


def planted_errors(audit: Any) -> bool:
    """Whether the findings are exactly the errors planted in er-001."""
    expected = json.loads((SAMPLES / "er-001/expected.json").read_text())["findings"]
    keys = ("check", "lineIds", "amountCents")

    def sort(findings: Any) -> list[str]:
        return sorted(json.dumps([finding.get(key) for key in keys]) for finding in findings)

    assert len(expected) == 4
    return sort(audit["findings"]) == sort(expected)


def _address(variable: str, **changes: str) -> str:
    url = os.environ.get(variable)
    if not url:
        pytest.fail(f"{variable} is not set; run make verify-python")
    # Always this machine, without looking the name up, which conftest.py forbids.
    return make_conninfo(url, hostaddr="127.0.0.1", **changes)


def owner_url(name: str) -> str:
    return _address("DATABASE_URL", dbname=name)


@contextmanager
def new_database(template: str | None = None) -> Iterator[str]:
    """The name of a database that is dropped afterwards."""
    name = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(_address("DATABASE_URL"), autocommit=True) as server:
        source = sql.Identifier(template or "template1")
        server.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(name), source)
        )
        try:
            yield name
        finally:
            drop = sql.SQL("DROP DATABASE {} WITH (FORCE)")
            server.execute(drop.format(sql.Identifier(name)))


def migrate(name: str) -> None:
    with psycopg.connect(owner_url(name)) as owner:
        for file in sorted((ROOT / "services/api/migrations").glob("*.sql")):
            owner.execute(file.read_text().split("-- +goose Down")[0].encode())


class Database:
    """The owner's connection sets up and inspects. The service gets `url` only."""

    def __init__(self, name: str, owner: psycopg.Connection) -> None:
        self.name = name
        self.owner = owner
        self.owner_url = owner_url(name)
        self.url = _address("AI_DATABASE_URL", dbname=name)

    def all(self, query: str, *values: object) -> list[Any]:
        return self.owner.execute(query.encode(), values).fetchall()

    def one(self, query: str, *values: object) -> Any:
        (row,) = self.all(query, *values)
        return row[0] if len(row) == 1 else row

    def run(self, query: str, *values: object) -> None:
        self.owner.execute(query.encode(), values)

    def add_case(
        self, samples: Path = SAMPLES, folder: str = "er-001", kind: str = "extract"
    ) -> uuid.UUID:
        """What the API saves for a new case."""
        case: uuid.UUID = self.one(
            """WITH s AS (INSERT INTO app.sessions (token_hash, expires_at)
                VALUES (sha256(gen_random_uuid()::text::bytea), now() + interval '1 day')
                RETURNING id)
            INSERT INTO app.cases (session_id, title) SELECT id, 'Test' FROM s RETURNING id"""
        )
        for pdf in sorted((samples / folder).glob("*.pdf")):
            self.run(
                """INSERT INTO app.documents
                    (case_id, kind, storage_path, content_sha256, page_count)
                VALUES (%s, %s, %s, %s, 1)""",
                case,
                pdf.stem,
                f"{folder}/{pdf.name}",
                hashlib.sha256(pdf.read_bytes()).hexdigest(),
            )
        self.run("INSERT INTO app.jobs (case_id, kind) VALUES (%s, %s)", case, kind)
        return case

    def state(self, case: uuid.UUID) -> tuple[str, str, int]:
        """The case's status, and its latest job's status and attempts."""
        state: tuple[str, str, int] = self.one(
            """SELECT c.status, j.status, j.attempts FROM app.cases c JOIN app.jobs j
            ON j.case_id = c.id WHERE c.id = %s ORDER BY j.created_at DESC LIMIT 1""",
            case,
        )
        return state

    def events(self, case: uuid.UUID) -> list[str]:
        query = "SELECT message FROM app.case_events WHERE case_id = %s ORDER BY id"
        return [message for (message,) in self.all(query, case)]

    def results(self, case: uuid.UUID) -> str:
        """Everything a user sees of a case, for comparing two cases."""
        found = self.one(
            """SELECT c.status, c.failure_reason,
                (SELECT jsonb_agg(jsonb_build_array(kind, data, unclear_fields) ORDER BY kind)
                    FROM app.extractions WHERE case_id = c.id),
                (SELECT jsonb_agg(data) FROM app.audits WHERE case_id = c.id),
                (SELECT jsonb_agg(jsonb_build_array(type, message) ORDER BY id)
                    FROM app.case_events WHERE case_id = c.id)
            FROM app.cases c WHERE id = %s""",
            case,
        )
        return json.dumps(found, sort_keys=True)

    def sweep(self) -> None:
        """What the API's sweep does with jobs that still have attempts, once leases expire."""
        self.run(
            """UPDATE app.jobs SET status = 'queued', lease_expires_at = NULL, updated_at = now()
            WHERE status = 'running' AND attempts < 3"""
        )

    def skip_delay(self) -> None:
        """Make every waiting job due."""
        self.run("UPDATE app.jobs SET updated_at = now() - interval '1 hour' WHERE attempts > 0")

    def wait_for_blocked(self, connections: int) -> None:
        """Until that many connections wait for a lock."""
        until(
            lambda: (
                self.one(
                    """SELECT count(*) FROM pg_stat_activity
                    WHERE datname = current_database() AND wait_event_type = 'Lock'"""
                )
                >= connections
            )
        )


def until(condition: Any, seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "The condition was never met"
        time.sleep(0.02)
