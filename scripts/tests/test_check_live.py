"""The check after a deployment, run against a stand-in for the three services."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from check_live import CheckFailed, Target, run

POLICY = "default-src 'none'; connect-src 'self' {api}"
CASE = "/v1/cases/11111111-1111-4111-8111-111111111111"


class Stand(ThreadingHTTPServer):
    """One server plays all three. `faults` breaks one thing at a time."""

    faults: set[str]
    cases: list[str]
    asked: list[str]
    forged: list[bool]  # for each new session, whether it brought forged addresses

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class Handler(BaseHTTPRequestHandler):
    server: Stand

    def log_message(self, *args: Any) -> None:
        pass

    def answer(self, status: int, body: Any = None, **headers: str) -> None:
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        self.send_response(status)
        faults = self.server.faults
        if "no hsts" not in faults:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        if "no policy" not in faults:
            self.send_header("Content-Security-Policy", POLICY.format(api=self.server.url))
        if "old version" not in faults:
            self.send_header("X-Commit", "abc")
        if "no origin" not in faults:
            self.send_header("Access-Control-Allow-Origin", self.server.url)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self.server.asked.append(self.path)
        if self.path == "/healthz":
            if "asleep" in self.server.faults:
                self.server.faults.remove("asleep")
                return self.answer(503)
            return self.answer(200, {"status": "ok"})
        if self.path == "/":
            return self.answer(200, b'<script src="/_next/static/a.js"></script>')
        if self.path in ("/_next/static/a.js", "/favicon.ico"):
            return self.answer(200, b"x")
        if self.path == "/v1/samples":
            return self.answer(200, {"samples": [{"id": "er-001"}]})
        if self.path == "/v1/cases":
            return self.answer(200, {"cases": [{"id": case} for case in self.server.cases]})
        if self.path == CASE:
            findings: list[object] = [] if "no findings" in self.server.faults else [{}]
            return self.answer(200, {"case": {"status": "ready"}, "audit": {"findings": findings}})
        if self.path == f"{CASE}/documents/bill":
            return self.answer(200, b"%PDF-1.7")
        return self.answer(404)

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/v1/sessions":
            self.server.forged.append("X-Forwarded-For" in self.headers)
            # The first session is the check's own; the ones after it are the probe.
            if len(self.server.forged) > 10 and "no limit" not in self.server.faults:
                return self.answer(429)
            return self.answer(201, {"token": "t"})
        if self.path in ("/internal/wake", "/internal/sweep"):
            return self.answer(202 if "open internals" in self.server.faults else 401)
        if self.path == "/v1/cases":
            if body != b'{"sampleId": "er-001"}' and "takes uploads" not in self.server.faults:
                return self.answer(400)
            self.server.cases.append("new")
            return self.answer(201, {"id": CASE.rsplit("/", 1)[1]})
        return self.answer(404)

    def do_PUT(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.answer(201 if "takes uploads" in self.server.faults else 405)

    def do_DELETE(self) -> None:
        self.server.cases.clear()
        self.answer(204)


@pytest.fixture
def stand() -> Iterator[Stand]:
    server = Stand(("127.0.0.1", 0), Handler)
    server.faults, server.cases, server.asked, server.forged = set(), [], [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def check(stand: Stand, commit: str = "abc", wait: float = 5, probe_limit: bool = False) -> None:
    target = Target(stand.url, stand.url, stand.url, commit)
    run(target, wait_seconds=wait, pause_seconds=0.01, probe_limit=probe_limit)


def test_a_working_deployment_passes_and_leaves_no_case(stand: Stand) -> None:
    stand.faults.add("asleep")
    check(stand)
    assert stand.cases == [] and CASE in stand.asked


def test_without_a_commit_any_version_is_checked(stand: Stand) -> None:
    stand.faults.add("old version")
    check(stand, commit="")


@pytest.mark.parametrize(
    ("fault", "says"),
    [
        ("old version", "did not answer"),
        ("no hsts", "Strict-Transport-Security"),
        ("no policy", "Content-Security-Policy"),
        ("no origin", "origin"),
        ("takes uploads", "upload"),
        ("no findings", "findings"),
        ("open internals", "secret"),
    ],
)
def test_a_broken_deployment_fails(stand: Stand, fault: str, says: str) -> None:
    stand.faults.add(fault)
    with pytest.raises(CheckFailed, match=says):
        check(stand, wait=0.2)


def test_the_limit_is_measured_when_asked_for(stand: Stand) -> None:
    check(stand, probe_limit=True)
    assert stand.forged == [False] + [True] * 10


def test_a_limit_that_forged_headers_get_around_fails(stand: Stand) -> None:
    stand.faults.add("no limit")
    with pytest.raises(CheckFailed, match="session limit"):
        check(stand, probe_limit=True)


def test_the_limit_is_left_alone_after_a_deployment(stand: Stand) -> None:
    check(stand)
    assert stand.forged == [False]
