from typing import Any

import pytest
from database import ROOT, SAMPLES
from fastapi.testclient import TestClient
from medbill_ai import main
from medbill_ai.main import (
    PUBLISHED_PASSWORD,
    PUBLISHED_SECRET,
    Settings,
    SettingsError,
    create_app,
)

SECRET = "test-wake-secret-0123456789abcdef"  # noqa: S105
LOCAL = {
    "AI_DATABASE_URL": f"postgres://medbill_ai_local:{PUBLISHED_PASSWORD}@localhost:1/none",
    "AI_WAKE_SECRET": PUBLISHED_SECRET,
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


def test_the_shared_secret_wakes_the_worker() -> None:
    client, worker = make_client()
    response = client.post("/internal/wake", headers={"Authorization": f"Bearer {SECRET}"})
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
        ({"AI_DATABASE_URL": f"{HOSTED}?sslmode=require"}, "AI_WAKE_SECRET"),
        (
            {
                "AI_DATABASE_URL": f"postgres://ai:{PUBLISHED_PASSWORD}@db.example/m?sslmode=require",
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


def test_hosted_settings_with_real_secrets_are_accepted() -> None:
    hosted = {"AI_DATABASE_URL": f"{HOSTED}?sslmode=require", "AI_WAKE_SECRET": SECRET}
    assert Settings.from_env({**LOCAL, **hosted}).wake_secret == SECRET


@pytest.mark.parametrize("missing", ["AI_DATABASE_URL", "AI_WAKE_SECRET", "GEMINI_API_KEY"])
def test_the_service_does_not_start_without_its_settings(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    monkeypatch.setattr(main, "serve", lambda *args: pytest.fail("The service started"))
    for name, value in {**LOCAL, "GEMINI_API_KEY": "test-key"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv(missing)
    with pytest.raises(SystemExit, match=missing):
        main.main()


@pytest.mark.parametrize("file", ["Makefile", ".env.example", "scripts/local-ai-login.sql"])
def test_the_published_values_are_the_ones_refused(file: str) -> None:
    text = (ROOT / file).read_text()
    assert PUBLISHED_PASSWORD in text
    assert file.endswith(".sql") or PUBLISHED_SECRET in text
