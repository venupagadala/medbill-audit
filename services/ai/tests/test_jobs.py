"""The locking rule in docs/architecture/03-system-parts.md, against a real Postgres."""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta

import psycopg
import pytest
from database import Database
from medbill_ai import pdf, provider
from medbill_ai.jobs import LEASE, Event, Job, JobLost, Queue, WrongRole, connect
from medbill_contracts.models import CaseStatus

EVENT = Event("step", "Something happened.")


@pytest.fixture
def queue(db: Database) -> Iterator[Queue]:
    with connect(db.url) as queue:
        yield queue


def claimed(queue: Queue) -> Job:
    job = queue.claim()
    assert job
    return job


@contextmanager
def holding(db: Database, lock: str) -> Iterator[None]:
    with psycopg.connect(db.owner_url) as other:
        other.execute(lock.encode())
        yield


def in_background(work: Callable[[], object]) -> Callable[[], BaseException | None]:
    """Start `work`. Calling the result waits for it and returns what it raised."""
    raised: list[BaseException] = []

    def run() -> None:
        try:
            work()
        except BaseException as error:
            raised.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def finish() -> BaseException | None:
        thread.join(20)
        assert not thread.is_alive()
        return raised[0] if raised else None

    return finish


def test_a_claim_counts_the_attempt_and_sets_a_lease(db: Database, queue: Queue) -> None:
    case = db.add_case()
    job = claimed(queue)
    assert (job.case_id, job.kind, job.attempt) == (case, "extract", 1)
    # Seen from another connection, so it is committed.
    assert db.state(case) == ("queued", "running", 1)
    left = db.one("SELECT lease_expires_at - now() FROM app.jobs")
    assert LEASE - timedelta(seconds=10) < left <= LEASE
    assert queue.claim() is None


def test_the_lease_outlasts_reading_one_document() -> None:
    assert LEASE.total_seconds() > 2 * (pdf.TIMEOUT_SECONDS + provider.TIMEOUT_SECONDS)


def test_a_claim_skips_a_job_another_worker_is_claiming(db: Database, queue: Queue) -> None:
    db.add_case()
    second = db.add_case()
    first_only = "SELECT FROM app.jobs ORDER BY created_at LIMIT 1 FOR UPDATE"
    with holding(db, first_only):
        assert claimed(queue).case_id == second
        assert queue.claim() is None


def test_claiming_and_renewing_do_not_wait_for_the_case(db: Database, queue: Queue) -> None:
    db.add_case()
    with holding(db, "SELECT FROM app.cases FOR UPDATE"):
        finish = in_background(lambda: queue.renew(claimed(queue)))
        assert finish() is None


def test_two_workers_never_claim_the_same_job(db: Database) -> None:
    for _ in range(12):
        db.add_case()
    taken: list[Job] = []

    def work() -> None:
        with connect(db.url) as queue:
            while job := queue.claim():
                taken.append(job)

    for finish in [in_background(work) for _ in range(4)]:
        assert finish() is None
    assert len(taken) == len({job.id for job in taken}) == 12


def test_other_kinds_of_job_and_spent_ones_are_left_alone(db: Database, queue: Queue) -> None:
    db.add_case(kind="answer")
    db.add_case()
    db.run("UPDATE app.jobs SET attempts = 3 WHERE kind = 'extract'")
    db.skip_delay()
    assert queue.claim() is None
    assert queue.seconds_until_next() is None


@pytest.mark.parametrize(("attempts", "minutes"), [(1, 1), (2, 5)])
def test_a_job_put_back_waits_before_it_is_due(
    db: Database, queue: Queue, attempts: int, minutes: int
) -> None:
    db.add_case()
    db.run("UPDATE app.jobs SET attempts = %s, updated_at = now()", attempts)
    assert queue.claim() is None
    wait = queue.seconds_until_next()
    assert wait and minutes * 60 - 10 < wait <= minutes * 60
    db.run("UPDATE app.jobs SET updated_at = now() - make_interval(mins => %s)", minutes)
    assert claimed(queue).attempt == attempts + 1


def test_renewing_extends_the_lease_and_keeps_the_attempt(db: Database, queue: Queue) -> None:
    case = db.add_case()
    job = claimed(queue)
    db.run("UPDATE app.jobs SET lease_expires_at = now()")
    queue.renew(job)
    assert db.state(case) == ("queued", "running", 1)
    assert db.one("SELECT lease_expires_at > now() + interval '4 minutes' FROM app.jobs")


# What can happen to a job while its worker is busy.
LOST = {
    "taken over by a second worker": "UPDATE app.jobs SET attempts = attempts + 1",
    "put back by the sweep": "UPDATE app.jobs SET status = 'queued', lease_expires_at = NULL",
    "failed by the sweep": "UPDATE app.jobs SET status = 'failed', lease_expires_at = NULL",
    "deleted with its case": "DELETE FROM app.cases",
}


@pytest.mark.parametrize("change", LOST.values(), ids=LOST.keys())
def test_a_worker_that_lost_its_job_writes_nothing(db: Database, queue: Queue, change: str) -> None:
    db.add_case()
    job = claimed(queue)
    db.run(change)
    everything = """SELECT (SELECT json_agg(c) FROM app.cases c),
        (SELECT json_agg(j) FROM app.jobs j),
        (SELECT count(*) FROM app.case_events)"""
    before = db.one(everything)
    writes: list[Callable[[], None]] = [
        lambda: queue.renew(job),
        lambda: queue.start_reading(job, EVENT),
        lambda: queue.start_checking(job, EVENT),
        lambda: queue.finish(job, CaseStatus.ready, EVENT),
        lambda: queue.fail(job, "No", "no"),
        lambda: queue.put_back(job, EVENT, "no"),
    ]
    for write in writes:
        with pytest.raises(JobLost):
            write()
    assert db.one(everything) == before


def test_a_write_that_waited_for_the_job_checks_it_again(db: Database, queue: Queue) -> None:
    case = db.add_case()
    job = claimed(queue)
    with holding(db, "UPDATE app.jobs SET attempts = attempts + 1"):
        finish = in_background(lambda: queue.finish(job, CaseStatus.ready, EVENT))
        db.wait_for_blocked(1)
    assert isinstance(finish(), JobLost)
    assert db.state(case) == ("queued", "running", 2)
    assert db.events(case) == []


def test_a_write_and_a_deletion_do_not_deadlock(db: Database, queue: Queue) -> None:
    """Holding the job makes the two overlap. In the wrong order Postgres ends one of them."""
    case = db.add_case()
    job = claimed(queue)

    def delete() -> None:
        with psycopg.connect(db.owner_url) as api:
            api.execute("DELETE FROM app.cases WHERE id = %s", [case])

    with holding(db, "SELECT FROM app.jobs FOR UPDATE"):
        written = in_background(lambda: queue.finish(job, CaseStatus.ready, EVENT))
        db.wait_for_blocked(1)
        deleted = in_background(delete)
        db.wait_for_blocked(2)
    assert (written(), deleted()) == (None, None)
    assert db.one("SELECT count(*) FROM app.case_events") == 0


def test_a_write_does_not_wait_for_rows_added_to_the_case(db: Database, queue: Queue) -> None:
    """Adding a row that refers to the case locks its key, which must not hold the worker up."""
    case = db.add_case()
    job = claimed(queue)
    with holding(db, "SELECT FROM app.cases FOR KEY SHARE"):
        assert in_background(lambda: queue.finish(job, CaseStatus.ready, EVENT))() is None
    assert db.state(case) == ("ready", "done", 1)


def test_the_service_refuses_the_owner_role(db: Database) -> None:
    with pytest.raises(WrongRole), connect(db.owner_url):
        pass


@pytest.mark.parametrize(
    "permission",
    [
        "SELECT (id) ON app.sessions",
        "UPDATE (expires_at) ON app.sessions",
        "DELETE ON app.sessions",
        "INSERT (case_id) ON app.approvals",
        "DELETE ON app.approvals",
        "INSERT ON app.audit_log",
        "UPDATE (action) ON app.audit_log",
    ],
)
def test_the_service_refuses_a_role_that_may_do_too_much(db: Database, permission: str) -> None:
    db.run(f"GRANT {permission} TO medbill_ai")
    with pytest.raises(WrongRole), connect(db.url):
        pass


def test_the_service_connects_with_the_limited_role(db: Database, queue: Queue) -> None:
    user, superuser, member = queue._connection.execute(
        """SELECT current_user::text, rolsuper, pg_has_role(current_user, 'medbill_ai', 'MEMBER')
        FROM pg_roles WHERE rolname = current_user"""
    ).fetchone() or ("", True, False)
    assert (user, superuser, member) == ("medbill_ai_local", False, True)
    for forbidden in (
        "SELECT FROM app.sessions",
        "INSERT INTO app.approvals (case_id, content_hash) VALUES (gen_random_uuid(), 'x')",
        "INSERT INTO app.audit_log (action) VALUES ('x')",
        "INSERT INTO app.jobs (case_id, kind) VALUES (gen_random_uuid(), 'extract')",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            queue._connection.execute(forbidden.encode())


def test_model_calls_are_counted_per_day_up_to_the_limit(db: Database, queue: Queue) -> None:
    db.run("INSERT INTO app.model_calls VALUES ((now() AT TIME ZONE 'UTC')::date - 1, 99)")
    assert [queue.count_model_call(2) for _ in range(4)] == [True, True, False, False]
    assert db.all("SELECT calls FROM app.model_calls ORDER BY day") == [(99,), (2,)]


@pytest.mark.parametrize("zone", ["Etc/GMT-14", "Etc/GMT+12"])
def test_the_day_is_the_same_in_every_time_zone(db: Database, queue: Queue, zone: str) -> None:
    """At any moment, the date in at least one of these zones is not the UTC date."""
    queue._connection.execute("SELECT set_config('TimeZone', %s, false)", [zone])
    assert queue.count_model_call(1)
    assert db.one("SELECT day = (now() AT TIME ZONE 'UTC')::date FROM app.model_calls")


def test_the_oldest_job_is_claimed_first(db: Database, queue: Queue) -> None:
    cases = [db.add_case() for _ in range(3)]
    for age, case in enumerate(cases):
        db.run(
            "UPDATE app.jobs SET created_at = now() - make_interval(mins => %s) WHERE case_id = %s",
            age,
            case,
        )
    assert [claimed(queue).case_id for _ in cases] == cases[::-1]


def test_reading_again_does_not_move_the_status_backwards(db: Database, queue: Queue) -> None:
    case = db.add_case()
    db.run("UPDATE app.cases SET status = 'checking'")
    queue.start_reading(claimed(queue), EVENT)
    assert db.state(case)[0] == "checking"


def test_statements_have_a_time_limit(queue: Queue) -> None:
    assert queue._connection.execute("SHOW statement_timeout").fetchone() == ("10s",)
