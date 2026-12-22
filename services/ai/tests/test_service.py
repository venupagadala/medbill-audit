"""The real Go API, Python service and Postgres together, without a model or with a fake one."""

import json
import os
import shutil
import socket
import subprocess  # noqa: S404
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from ai_fakes import UNSURE_BILL, UNSURE_EOB
from database import ROOT, SAMPLES, Database, until
from medbill_ai.jobs import Event, JobLost, connect
from medbill_contracts.models import CaseStatus
from test_jobs import claimed, holding, in_background

WAKE_SECRET = "test-wake-secret-0123456789abcdef"  # noqa: S105
SWEEP_SECRET = "test-sweep-secret-0123456789abcdef"  # noqa: S105


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests call services on this machine, and nothing else."""
    connect_to = socket.socket.connect

    def local_only(self: socket.socket, address: Any) -> None:
        assert address[0] == "127.0.0.1", "A test tried to use the network"
        connect_to(self, address)

    monkeypatch.setattr(socket.socket, "connect", local_only)


@pytest.fixture(scope="session")
def api_binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    binary = tmp_path_factory.mktemp("api") / "api"
    subprocess.run(  # noqa: S603
        ["go", "build", "-o", binary, "./cmd/api"],  # noqa: S607
        cwd=ROOT / "services/api",
        check=True,
    )
    return binary


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


class Services:
    def __init__(self, db: Database, api_binary: Path, folder: Path) -> None:
        self.db, self.token = db, ""
        # Without results saved in advance, so that each case needs the Python service.
        self.samples = folder / "samples"
        shutil.copytree(SAMPLES, self.samples, ignore=shutil.ignore_patterns("results.json"))
        unsure = shutil.copytree(self.samples / "er-001", self.samples / "unsure")
        meta = json.loads((unsure / "sample.json").read_text())
        (unsure / "sample.json").write_text(json.dumps(meta | {"id": "unsure"}))
        (unsure / "bill.pdf").write_bytes(UNSURE_BILL)
        (unsure / "eob.pdf").write_bytes(UNSURE_EOB)
        self.log = folder / "log"
        self.api_port, self.ai_port = free_port(), free_port()
        self.running: list[subprocess.Popen[bytes]] = []
        self.start(
            [str(api_binary)],
            self.api_port,
            DATABASE_URL=urlsplit(os.environ["DATABASE_URL"])._replace(path=f"/{db.name}").geturl(),
            WEB_ORIGIN="http://localhost:3000",
            AI_URL=f"http://127.0.0.1:{self.ai_port}",
            SWEEP_SECRET=SWEEP_SECRET,
        )

    def start(self, command: list[str], port: int, **env: str) -> subprocess.Popen[bytes]:
        shared = {
            "PATH": os.environ["PATH"],
            "PORT": str(port),
            "SAMPLES_DIR": str(self.samples),
            "AI_WAKE_SECRET": WAKE_SECRET,
        }
        with self.log.open("ab") as log:
            process = subprocess.Popen(command, env=shared | env, stdout=log, stderr=log)  # noqa: S603
        self.running.append(process)
        until(lambda: self.healthy(port))
        return process

    def start_ai(self) -> subprocess.Popen[bytes]:
        """The service as it is deployed, without a key."""
        command = [sys.executable, "-m", "medbill_ai.main"]
        return self.start(command, self.ai_port, AI_DATABASE_URL=self.db.url)

    def start_ai_with_fake_model(self, **env: str) -> subprocess.Popen[bytes]:
        script = str(Path(__file__).with_name("fake_model_service.py"))
        return self.start(
            [sys.executable, script], self.ai_port, AI_DATABASE_URL=self.db.url, **env
        )

    def healthy(self, port: int) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz") as response:
                return bool(response.status == 200)
        except OSError:
            return False

    def call(self, method: str, path: str, body: object = None, token: str = "") -> tuple[int, Any]:
        request = urllib.request.Request(  # noqa: S310
            f"http://127.0.0.1:{self.api_port}{path}",
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {token or self.token}"},
        )
        try:
            with urllib.request.urlopen(request) as response:  # noqa: S310
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def new_case(self, sample: str = "er-001") -> str:
        _, session = self.call("POST", "/v1/sessions")
        self.token = session["token"]
        status, case = self.call("POST", "/v1/cases", {"sampleId": sample})
        assert (status, case["status"]) == (201, "queued")
        return f"/v1/cases/{case['id']}"

    def sweep(self) -> dict[str, int]:
        status, result = self.call("POST", "/internal/sweep", token=SWEEP_SECRET)
        assert status == 200
        counts: dict[str, int] = result
        return counts

    def wait_until_ready(self, path: str) -> Any:
        ended = ("ready", "needs_review", "failed")
        until(lambda: self.call("GET", path)[1]["case"]["status"] in ended)
        return self.call("GET", path)[1]


@pytest.fixture
def services(db: Database, api_binary: Path, tmp_path: Path) -> Iterator[Services]:
    started = Services(db, api_binary, tmp_path)
    yield started
    for process in started.running:
        process.kill()
        process.wait()


def test_from_creating_a_case_to_reading_its_findings(services: Services) -> None:
    services.start_ai()
    path = services.new_case()
    detail = services.wait_until_ready(path)
    assert detail["case"]["status"] == "ready"
    assert len(detail["bill"]["lines"]) == 10
    assert len(detail["audit"]["checks"]) == 4
    found = [finding["lineIds"] for finding in detail["audit"]["findings"]]
    assert ["bill-6", "bill-7"] in found
    events = services.call("GET", f"{path}/events")[1]["events"]
    assert [event["message"] for event in events][0] == "We are reading your documents."
    assert len(events) == 5

    log = services.log.read_text()
    assert "outcome=done" in log and "no model is set" in log
    for text in (services.token, WAKE_SECRET, "password", "Example Valley", "DEMO-"):
        assert text not in log


def test_without_a_key_unclear_columns_are_left_to_the_user(services: Services) -> None:
    services.start_ai()
    detail = services.wait_until_ready(services.new_case("unsure"))
    assert detail["case"]["status"] == "needs_review"
    unclear = [field["path"] for field in detail["unclearFields"]]
    assert "/bill/lines/0/chargeCents" in unclear and "/eob/lines/0/patientOwesCents" in unclear


def test_a_failed_case_can_be_retried(services: Services) -> None:
    path = services.new_case()
    # A worker that stopped three times.
    services.db.run(
        "UPDATE app.jobs SET status = 'running', attempts = 3, lease_expires_at = now()"
    )
    assert services.sweep()["failed"] == 1
    case = services.wait_until_ready(path)["case"]
    assert (case["status"], bool(case["failureReason"])) == ("failed", True)

    services.start_ai()
    status, case = services.call("POST", f"{path}/retry")
    assert (status, case["status"], "failureReason" in case) == (202, "queued", False)
    assert services.wait_until_ready(path)["case"]["status"] == "ready"


def test_a_killed_service_loses_nothing(services: Services) -> None:
    ai = services.start_ai_with_fake_model(STUCK_MODEL="1")
    path = services.new_case("unsure")
    until(lambda: services.db.all("SELECT FROM app.model_calls"))
    ai.kill()
    ai.wait()

    services.db.run("UPDATE app.jobs SET lease_expires_at = now()")  # Five minutes later.
    services.start_ai_with_fake_model()
    assert services.sweep()["requeued"] == 1
    services.db.skip_delay()  # One minute later.
    services.sweep()
    detail = services.wait_until_ready(path)
    assert detail["case"]["status"] == "ready"
    events = services.call("GET", f"{path}/events")[1]["events"]
    assert len(events) == len({event["message"] for event in events}) == 5


ORDERS = [("write", "sweep", "delete"), ("sweep", "delete", "write"), ("delete", "write", "sweep")]


@pytest.mark.parametrize("order", ORDERS, ids="-".join)
def test_a_write_a_sweep_a_deletion_and_a_second_worker_at_once(
    services: Services, order: tuple[str, ...]
) -> None:
    """Holding the job makes them overlap. With any other lock order Postgres ends one."""
    db, path = services.db, services.new_case()
    with connect(db.url) as first, connect(db.url) as second:
        job = claimed(first)
        db.run("UPDATE app.jobs SET lease_expires_at = now() - interval '1 second'")
        actions = {
            "write": lambda: first.finish(job, CaseStatus.ready, Event("step", "Done.")),
            "sweep": services.sweep,
            "delete": lambda: deleted.append(services.call("DELETE", path)[0]),
        }
        deleted: list[int] = []
        started = {}
        with holding(db, "SELECT FROM app.jobs FOR UPDATE"):
            for waiting, name in enumerate(order, start=1):
                started[name] = in_background(actions[name])
                db.wait_for_blocked(waiting)
            assert second.claim() is None
        raised = {name: finish() for name, finish in started.items()}
        assert raised["sweep"] is None and raised["delete"] is None
        assert raised["write"] is None or isinstance(raised["write"], JobLost)
        assert deleted == [204]
        assert (
            db.one("SELECT (SELECT count(*) FROM app.cases) + (SELECT count(*) FROM app.jobs)") == 0
        )
        assert second.claim() is None
