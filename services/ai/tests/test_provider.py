import json
import urllib.error
import urllib.request
from email.message import Message
from typing import Any

import pytest
from ai_fakes import make_pdf, rows
from medbill_ai.mask import MaskedText, mask
from medbill_ai.pdf import read_pdf
from medbill_ai.provider import DEFAULT_MODEL, Gemini, ProviderError, Transport


@pytest.fixture(scope="module")
def document() -> MaskedText:
    return mask(read_pdf(make_pdf(rows("Patient: Jane Testperson", "Amount $5.00"))))


def saved(finish: str = "STOP", text: str = '{"a": 1}') -> bytes:
    parts = [{"text": "thinking", "thought": True}, {"text": text}]
    candidate = {"content": {"parts": parts, "role": "model"}, "finishReason": finish}
    return json.dumps({"candidates": [candidate]}).encode()


def complete(transport: Transport, document: MaskedText) -> str:
    return Gemini("test-key", "some-model", transport).complete("do", document, {"type": "object"})


def test_request_holds_masked_text_and_asks_for_json(document: MaskedText) -> None:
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
def test_bad_replies_are_errors(raw: bytes, document: MaskedText) -> None:
    with pytest.raises(ProviderError):
        complete(lambda request: raw, document)


@pytest.mark.parametrize(
    "error",
    [urllib.error.HTTPError("url", 429, "Jane Testperson", Message(), None), TimeoutError()],
)
def test_transport_errors_carry_no_reply(error: OSError, document: MaskedText) -> None:
    def fail(request: urllib.request.Request) -> bytes:
        raise error

    with pytest.raises(ProviderError) as raised:
        complete(fail, document)
    assert "Testperson" not in str(raised.value)
    assert raised.value.__suppress_context__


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
