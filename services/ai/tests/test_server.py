"""The running server, reached over real connections on this machine."""

import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn
from medbill_ai.main import create_app
from medbill_ai.server import RequestDeadline

DEADLINE = 0.5
HEALTH = b"GET /healthz HTTP/1.1\r\nHost: test\r\n\r\n"


@pytest.fixture
def no_network() -> None:
    """These tests open connections to this machine, which the usual block refuses."""


class Quick(RequestDeadline):
    deadline_seconds = DEADLINE


@pytest.fixture(scope="module")
def port() -> Iterator[int]:
    worker: Any = None
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        config = uvicorn.Config(create_app("x" * 32, worker), http=Quick, access_log=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.01)
        yield listener.getsockname()[1]
        server.should_exit = True
        thread.join()


def connect(port: int) -> socket.socket:
    return socket.create_connection(("127.0.0.1", port), timeout=5)


def closed_after(connection: socket.socket) -> float:
    """Seconds until the server hangs up. Fails if it is still open after five."""
    started = time.monotonic()
    while connection.recv(4096):
        pass
    return time.monotonic() - started


def response(connection: socket.socket) -> bytes:
    received = b""
    while not received.endswith(b'{"status":"ok"}'):
        data = connection.recv(4096)
        assert data, "The server hung up"
        received += data
    return received


@pytest.mark.parametrize(
    "sent",
    [
        b"",
        b"GET /healthz HTTP/1.1\r\nHost: test\r\n",
        b"POST /internal/wake HTTP/1.1\r\nHost: test\r\nContent-Length: 9\r\n\r\nx",
    ],
    ids=["nothing", "half the headers", "half the body"],
)
def test_an_unfinished_request_is_cut_off(port: int, sent: bytes) -> None:
    with connect(port) as connection:
        connection.sendall(sent)
        assert closed_after(connection) < 4


def test_sending_slowly_does_not_extend_the_deadline(port: int) -> None:
    with connect(port) as connection:
        connection.sendall(b"GET /healthz HTTP/1.1\r\n")
        started = time.monotonic()
        with pytest.raises(OSError):  # noqa: PT011
            while time.monotonic() - started < 4:
                connection.sendall(b"X-Slow: 1\r\n")
                time.sleep(0.1)
        assert time.monotonic() - started < 2


def test_half_a_second_request_on_a_kept_connection_is_cut_off(port: int) -> None:
    with connect(port) as connection:
        connection.sendall(HEALTH)
        assert response(connection).startswith(b"HTTP/1.1 200")
        connection.sendall(b"GET /healthz HTTP/1.1\r\n")
        assert closed_after(connection) < 4


def test_a_connection_in_use_outlives_the_deadline(port: int) -> None:
    with connect(port) as connection:
        for _ in range(4):
            connection.sendall(HEALTH)
            assert response(connection).startswith(b"HTTP/1.1 200")
            time.sleep(DEADLINE * 0.6)
