import socket
import sys
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

# The tests run in importlib mode, which does not put this directory on the path.
sys.path.append(str(Path(__file__).parent))

from database import Database, migrate, new_database, owner_url  # noqa: E402


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object) -> None:
        raise AssertionError("A test tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture(scope="session")
def migrated() -> Iterator[str]:
    with new_database() as name:
        migrate(name)
        yield name


@pytest.fixture
def db(migrated: str) -> Iterator[Database]:
    with new_database(migrated) as name:
        with psycopg.connect(owner_url(name), autocommit=True) as owner:
            yield Database(name, owner)
