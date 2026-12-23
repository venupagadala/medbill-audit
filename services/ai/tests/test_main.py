import logging
from typing import Any

import pytest
from database import ROOT, SAMPLES, Database
from fastapi.testclient import TestClient
from medbill_ai import main
from medbill_ai.jobs import WrongRole, connect
from medbill_ai.main import (
    PUBLISHED_PASSWORD,
    PUBLISHED_SECRETS,
    Settings,
    SettingsError,
    create_app,
)
from medbill_ai.server import RequestDeadline
from medbill_ai.worker import Worker
from psycopg.conninfo import make_conninfo

SECRET = "test-wake-secret-0123456789abcdef"  # noqa: S105
LOCAL = {
    "AI_DATABASE_URL": f"postgres://medbill_ai_local:{PUBLISHED_PASSWORD}@localhost:1/none",
    "AI_WAKE_SECRET": PUBLISHED_SECRETS[0],
    "SAMPLES_DIR": str(SAMPLES),
}


class RecordingWorker:
    def __init__(self) -> None:
        self.wakes = 0

    def wake(self) -> None:
        self.wakes += 1


def make_client() -> tuple[TestClient, RecordingWorker]:
    worker: Any = RecordingWorker()
    return TestClient(create_app(SECRET, worker)), worker


def test_health_needs_no_secret() -> None:
    client, _ = make_client()
    response = client.get("/healthz")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


@pytest.mark.parametrize("space", ["", " "])  # The API sends its secret untrimmed.
def test_the_shared_secret_wakes_the_worker(space: str) -> None:
    client, worker = make_client()
    headers = {"Authorization": f"Bearer {space}{SECRET}"}
    response = client.post("/internal/wake", headers=headers)
    assert (response.status_code, response.content, worker.wakes) == (202, b"", 1)


@pytest.mark.parametrize(
    "value",
    [None, "", SECRET, "Bearer", "Bearer ", f"Bearer {SECRET[:-1]}", f"Basic {SECRET}", "Bearer é"],
)
def test_any_other_caller_is_refused(value: str | None) -> None:
    client, worker = make_client()
    headers = {} if value is None else {"Authorization": value.encode("latin-1")}
    response = client.post("/internal/wake", headers=headers)
    assert (response.status_code, worker.wakes) == (401, 0)
    assert response.json()["code"] == "unauthorized"
    assert SECRET not in response.text


def test_the_secret_is_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    compared: list[tuple[int, int]] = []

    def compare(one: bytes, other: bytes) -> bool:
        compared.append((len(one), len(other)))
        return one == other

    monkeypatch.setattr("medbill_ai.main.hmac.compare_digest", compare)
    client, _ = make_client()
    client.post("/internal/wake", headers={"Authorization": "Bearer x"})
    assert compared == [(32, 32)]  # Always the length of a hash.


def test_settings_have_safe_defaults() -> None:
    settings = Settings.from_env(LOCAL)
    assert (settings.daily_calls, settings.port, settings.samples) == (20, 8081, SAMPLES)


HOSTED = "postgres://ai:real@db.example/medbill"


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        ({"AI_DATABASE_URL": ""}, "AI_DATABASE_URL"),
        ({"AI_DATABASE_URL": "postgres://user:hunter2@host:port/db"}, "AI_DATABASE_URL"),
        ({"AI_DATABASE_URL": "dbname=medbill"}, "AI_DATABASE_URL"),
        ({"AI_DATABASE_URL": HOSTED}, "sslmode"),
        ({"AI_DATABASE_URL": f"{HOSTED}?sslmode=prefer"}, "sslmode"),
        ({"AI_DATABASE_URL": "postgres://ai:real@localhost,db.example/medbill"}, "sslmode"),
        ({"AI_DATABASE_URL": f"{HOSTED}?sslmode=require"}, "verify-full"),
        ({"AI_DATABASE_URL": f"{HOSTED}?sslmode=verify-ca"}, "verify-full"),
        (
            {"AI_DATABASE_URL": f"{HOSTED}?sslmode=verify-full&sslrootcert=/no/ca.crt"},
            "certificate",
        ),
        ({"AI_DATABASE_URL": "postgres://ai:real@db.example:port/m?sslmode=verify-full"}, "valid"),
        ({"AI_DATABASE_URL": f"{HOSTED}?sslmode=verify-full"}, "AI_WAKE_SECRET"),
        (
            {
                "AI_DATABASE_URL": f"postgres://ai:{PUBLISHED_PASSWORD}@db.example/m?sslmode=verify-full",
                "AI_WAKE_SECRET": SECRET,
            },
            "AI_DATABASE_URL",
        ),
        ({"AI_WAKE_SECRET": ""}, "AI_WAKE_SECRET"),
        ({"AI_WAKE_SECRET": "short-secret"}, "AI_WAKE_SECRET"),
        ({"SAMPLES_DIR": "/nowhere"}, "SAMPLES_DIR"),
        ({"MODEL_DAILY_CALLS": "0"}, "MODEL_DAILY_CALLS"),
        ({"MODEL_DAILY_CALLS": "many"}, "MODEL_DAILY_CALLS"),
    ],
)
def test_the_service_refuses_unsafe_settings(changes: dict[str, str], named: str) -> None:
    with pytest.raises(SettingsError) as raised:
        Settings.from_env({**LOCAL, **changes})
    assert named in str(raised.value)
    for value in changes.values():
        assert not value or value not in str(raised.value)
    assert "hunter2" not in str(raised.value)


@pytest.mark.parametrize("secret", [*PUBLISHED_SECRETS, f" {PUBLISHED_SECRETS[0]}\n"])
def test_a_hosted_service_refuses_the_published_secrets(secret: str) -> None:
    hosted = {"AI_DATABASE_URL": f"{HOSTED}?sslmode=verify-full", "AI_WAKE_SECRET": secret}
    with pytest.raises(SettingsError, match="published placeholder"):
        Settings.from_env({**LOCAL, **hosted})


def test_spaces_do_not_count_towards_the_secret_s_length() -> None:
    with pytest.raises(SettingsError, match="at least 32"):
        Settings.from_env({**LOCAL, "AI_WAKE_SECRET": "short".ljust(40)})


def test_the_service_does_not_start_with_the_owner_role(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("uvicorn.run", lambda *a, **o: pytest.fail("The service started"))
    for name, value in {**LOCAL, "GEMINI_API_KEY": "test-key"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AI_DATABASE_URL", db.owner_url)
    with pytest.raises(SystemExit, match="medbill_ai role"):
        main.main()


def test_the_service_starts_while_the_database_is_away(monkeypatch: pytest.MonkeyPatch) -> None:
    """A paused database comes back later. The log says so, and health does not depend on it."""
    apps: list[Any] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **options: apps.append(app))
    away = LOCAL["AI_DATABASE_URL"].replace("localhost", "127.0.0.1")
    for name, value in {**LOCAL, "GEMINI_API_KEY": "k", "AI_DATABASE_URL": away}.items():
        monkeypatch.setenv(name, value)
    main.main()
    assert TestClient(apps[0]).get("/healthz").status_code == 200


def test_hosted_settings_with_real_secrets_are_accepted() -> None:
    hosted = {"AI_DATABASE_URL": f"{HOSTED}?sslmode=verify-full", "AI_WAKE_SECRET": SECRET}
    assert Settings.from_env({**LOCAL, **hosted}).wake_secret == SECRET


@pytest.mark.parametrize("missing", ["AI_DATABASE_URL", "AI_WAKE_SECRET"])
def test_the_service_does_not_start_without_its_settings(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    monkeypatch.setattr(main, "serve", lambda *args: pytest.fail("The service started"))
    for name, value in {**LOCAL, "GEMINI_API_KEY": "test-key"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv(missing)
    with pytest.raises(SystemExit, match=missing):
        main.main()


@pytest.mark.parametrize(
    ("key", "logged"),
    [
        (None, "no model is set"),
        ("", "no model is set"),
        (" \n", "no model is set"),
        ("test-key", "model set name=some-model"),
    ],
)
def test_the_key_is_optional_and_the_log_says_whether_a_model_is_set(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, key: str | None, logged: str
) -> None:
    caplog.set_level(logging.INFO)
    started: list[Any] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **options: started.append(app))
    monkeypatch.setattr(Worker, "check_database", lambda self: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    environment = {**LOCAL, "GEMINI_MODEL": "some-model"}
    if key is not None:
        environment["GEMINI_API_KEY"] = key
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    main.main()
    assert len(started) == 1
    assert logged in caplog.text and "test-key" not in caplog.text


def test_a_key_that_cannot_be_sent_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "serve", lambda *args: pytest.fail("The service started"))
    for name, value in {**LOCAL, "GEMINI_API_KEY": "hunter\t2"}.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit, match="API key") as stopped:
        main.main()
    assert "hunter" not in str(stopped.value)


@pytest.mark.parametrize("file", ["Makefile", ".env.example", "scripts/local-ai-login.sql"])
def test_the_published_values_are_the_ones_refused(file: str) -> None:
    text = (ROOT / file).read_text()
    assert PUBLISHED_PASSWORD in text
    assert file.endswith(".sql") or all(secret in text for secret in PUBLISHED_SECRETS)


# Privileges are granted to medbill_ai, so another membership could add some unnoticed.
@pytest.mark.parametrize(
    "memberships",
    [(), ("medbill_ai", "pg_monitor"), ("pg_read_all_data",)],
    ids=["none", "one more", "another"],
)
def test_the_login_must_belong_to_medbill_ai_alone(
    db: Database, memberships: tuple[str, ...]
) -> None:
    login = f"login_{db.name}"
    db.run(f"CREATE ROLE {login} LOGIN PASSWORD 'test-password'")
    try:
        for role in memberships:
            db.run(f"GRANT {role} TO {login}")
        url = make_conninfo(db.url, user=login, password="test-password")  # noqa: S106
        with pytest.raises(WrongRole), connect(url):
            pytest.fail("The login was accepted")
    finally:
        db.run(f"DROP ROLE {login}")


def test_the_service_limits_how_long_a_request_may_take(monkeypatch: pytest.MonkeyPatch) -> None:
    options: dict[str, Any] = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **given: options.update(given))
    monkeypatch.setattr(Worker, "check_database", lambda self: None)
    for name, value in LOCAL.items():
        monkeypatch.setenv(name, value)
    main.main()
    assert options["http"] is RequestDeadline


def test_health_says_which_commit_is_running(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0123abc")
    client, _ = make_client()
    assert client.get("/healthz").headers["x-commit"] == "0123abc"


def test_the_hosted_login_made_by_the_script_is_accepted(db: Database) -> None:
    # Without parameters, so that the script's % signs are not read as placeholders.
    db.owner.execute((ROOT / "scripts/hosted-logins.sql").read_bytes())
    # The script sets no password; the owner sets one by hand.
    db.run("ALTER ROLE medbill_ai_service PASSWORD 'test-password'")
    url = make_conninfo(db.url, user="medbill_ai_service", password="test-password")  # noqa: S106
    with connect(url) as queue:
        assert queue.claim() is None


# libpq reads these too, and they can send a local-looking address to another machine.
@pytest.mark.parametrize(
    ("variable", "url"),
    [
        ("PGHOSTADDR", LOCAL["AI_DATABASE_URL"]),
        ("PGSERVICE", LOCAL["AI_DATABASE_URL"]),
        (None, f"{LOCAL['AI_DATABASE_URL']}?service=elsewhere"),
    ],
    ids=["PGHOSTADDR", "PGSERVICE", "service in the address"],
)
def test_the_service_refuses_what_can_redirect_the_database(variable: str | None, url: str) -> None:
    environment = {**LOCAL, "AI_DATABASE_URL": url}
    if variable:
        environment[variable] = "192.0.2.1"
    with pytest.raises(SettingsError, match=variable or "service"):
        Settings.from_env(environment)
