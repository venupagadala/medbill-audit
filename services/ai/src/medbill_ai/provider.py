"""The model behind a small interface, and its Gemini implementation.

A provider accepts `MaskedText` only, so unmasked text cannot reach a model
without a type error here and a runtime error below.

The Gemini call has not been tested against the live service.
"""

import http.client
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, Protocol
from urllib.parse import quote

from medbill_ai.mask import MaskedText

DEFAULT_MODEL = "gemini-3.5-flash-lite"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT_SECONDS = 60
MAX_REPLY_BYTES = 1_000_000
MAX_OUTPUT_TOKENS = 16_000


class ProviderError(Exception):
    """The model could not be reached or gave no complete answer. Carries no bill text."""


class Provider(Protocol):
    def complete(self, instructions: str, document: MaskedText, schema: Mapping[str, Any]) -> str:
        """Return the model's reply, which the caller must treat as untrusted."""
        ...


Transport = Callable[[urllib.request.Request], bytes]


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would send the key and the bill to another address."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _send(request: urllib.request.Request) -> bytes:
    opener = urllib.request.build_opener(_NoRedirects)
    with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
        return bytes(response.read(MAX_REPLY_BYTES + 1))


class Gemini:
    def __init__(self, api_key: str, model: str, transport: Transport = _send) -> None:
        self._api_key = api_key
        self._url = ENDPOINT.format(model=quote(model, safe=""))
        self._transport = transport

    @classmethod
    def from_env(cls) -> "Gemini":
        # A stray newline would make the HTTP library quote the key in its error.
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise ProviderError("GEMINI_API_KEY is not set")
        return cls(key, os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL)

    def complete(self, instructions: str, document: MaskedText, schema: Mapping[str, Any]) -> str:
        if not isinstance(document, MaskedText):
            raise TypeError("Only masked text may be sent to a model")
        body = {
            "systemInstruction": {"parts": [{"text": instructions}]},
            "contents": [{"role": "user", "parts": [{"text": document.numbered()}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "maxOutputTokens": MAX_OUTPUT_TOKENS,
            },
            "store": False,  # Keep the request out of the project's logs.
        }
        request = urllib.request.Request(  # noqa: S310
            self._url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
            method="POST",
        )
        # Errors are not chained: an HTTP error holds the reply, which may quote the bill.
        try:
            raw = self._transport(request)
        except urllib.error.HTTPError as error:
            raise ProviderError(f"Gemini returned HTTP {error.code}") from None
        except (OSError, http.client.HTTPException):
            raise ProviderError("Gemini could not be reached") from None
        if len(raw) > MAX_REPLY_BYTES:
            raise ProviderError("Gemini's reply was too large")
        try:
            candidate = json.loads(raw)["candidates"][0]
            finished = candidate["finishReason"] == "STOP"
            text = "".join(
                part["text"] for part in candidate["content"]["parts"] if not part.get("thought")
            )
        except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
            raise ProviderError("Gemini's reply had an unexpected shape") from None
        if not finished:
            raise ProviderError("Gemini did not finish its reply")
        return text
