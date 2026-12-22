import json
import time
import urllib.error
import urllib.request
from email.message import Message
from typing import Any

import pytest
from ai_fakes import line, make_pdf, rows
from medbill_ai import provider
from medbill_ai.columns import TableText, question
from medbill_ai.pdf import parse
from medbill_ai.provider import DEFAULT_MODEL, Gemini, ProviderError, Transport
from medbill_ai.table import prepare


@pytest.fixture(scope="module")
def document() -> TableText:
    at = (40.0, 130.0, 220.0, 380.0, 460.0)
    page = line(200, "Date", "Code", "Description", "Balance", "Standard rate", at=at)
    page += line(218, "2026-10-14", "DEMO-301", "Chest image", "$10.00", "$140.00", at=at)
    prepared = prepare(parse(make_pdf(rows("Patient: Jane Testperson") + page)))
    ask = question(prepared.columns, [r.cells for r in prepared.charges], list(prepared.columns))
    assert ask
    return ask[0]


def saved(finish: str = "STOP", text: str = '{"a": 1}') -> bytes:
    parts = [{"text": "thinking", "thought": True}, {"text": text}]
    candidate = {"content": {"parts": parts, "role": "model"}, "finishReason": finish}
    return json.dumps({"candidates": [candidate]}).encode()


def complete(transport: Transport, document: TableText) -> str:
    return Gemini("test-key", "some-model", transport).complete("do", document, {"type": "object"})


def test_request_holds_the_question_and_asks_for_json(document: TableText) -> None:
    seen: list[urllib.request.Request] = []

    def transport(request: urllib.request.Request) -> bytes:
        seen.append(request)
        return saved()

    assert complete(transport, document) == '{"a": 1}'
    request = seen[0]
    assert request.full_url.endswith("/v1beta/models/some-model:generateContent")
    assert request.get_header("X-goog-api-key") == "test-key"
    assert isinstance(request.data, bytes)
    body: dict[str, Any] = json.loads(request.data)
    assert body["contents"][0]["parts"][0]["text"] == document.numbered()
    assert "Testperson" not in request.data.decode()
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["responseJsonSchema"] == {"type": "object"}
    assert body["store"] is False


def test_plain_text_is_not_accepted() -> None:
    with pytest.raises(TypeError):
        complete(lambda request: saved(), "Patient: Jane Testperson")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "raw",
    [b"<html>", b"{}", b'{"candidates": []}', saved("MAX_TOKENS"), b"x" * 1_000_001],
    ids=["not json", "empty", "blocked", "cut off", "huge"],
)
def test_bad_replies_are_errors(raw: bytes, document: TableText) -> None:
    with pytest.raises(ProviderError):
        complete(lambda request: raw, document)


@pytest.mark.parametrize(
    "error",
    [urllib.error.HTTPError("url", 429, "Jane Testperson", Message(), None), TimeoutError()],
)
def test_transport_errors_carry_no_reply(error: OSError, document: TableText) -> None:
    def fail(request: urllib.request.Request) -> bytes:
        raise error

    with pytest.raises(ProviderError) as raised:
        complete(fail, document)
    assert "Testperson" not in str(raised.value)
    assert raised.value.__context__ is None


def test_key_and_model_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ProviderError):
        Gemini.from_env()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert DEFAULT_MODEL in Gemini.from_env()._url
    monkeypatch.setenv("GEMINI_API_KEY", "test-key\n")
    monkeypatch.setenv("GEMINI_MODEL", "other-model")
    provider = Gemini.from_env()
    assert "other-model" in provider._url and provider._api_key == "test-key"


@pytest.mark.parametrize("key", ["", "secret\nsecond", "secret key", "secr\u00e9t"])
def test_an_unusable_key_is_refused_without_being_quoted(key: str) -> None:
    with pytest.raises(ProviderError) as refused:
        Gemini(key, "model")
    assert "secr" not in str(refused.value) and refused.value.__context__ is None


def test_no_failure_is_chained_or_quotes_the_request(document: TableText) -> None:
    def fail(request: urllib.request.Request) -> bytes:
        raise ValueError(f"Invalid header value {request.get_header('X-goog-api-key')}")

    with pytest.raises(ProviderError) as raised:
        complete(fail, document)
    assert "test-key" not in str(raised.value) and raised.value.__context__ is None


def test_a_call_has_an_overall_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    def trickle(request: urllib.request.Request, deadline: float) -> bytes:
        time.sleep(1)
        return b""

    monkeypatch.setattr(provider, "_read", trickle)
    monkeypatch.setattr(provider, "TIMEOUT_SECONDS", 0.05)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        provider._send(urllib.request.Request("https://example.invalid"))
    assert time.monotonic() - started < 0.5


@pytest.mark.parametrize(
    ("error", "temporary"),
    [
        *[
            (urllib.error.HTTPError("url", code, "", Message(), None), code not in (400, 401, 403))
            for code in (429, 500, 502, 503, 504, 400, 401, 403)
        ],
        (TimeoutError(), True),
        (urllib.error.URLError("refused"), True),
        (ValueError("bad header"), False),
    ],
)
def test_temporary_failures_are_told_apart(
    error: Exception, temporary: bool, document: TableText
) -> None:
    def fail(request: urllib.request.Request) -> bytes:
        raise error

    with pytest.raises(ProviderError) as raised:
        complete(fail, document)
    assert raised.value.temporary is temporary
