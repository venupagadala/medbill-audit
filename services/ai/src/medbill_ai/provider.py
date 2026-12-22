"""The model behind a small interface, and its Gemini implementation.

A provider accepts `TableText` only, which describes the columns of a table and holds
no value from any cell. Anything else is a type error here and a runtime error below.

No automated test calls the live service.
"""

import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any, Protocol
from urllib.parse import quote

from medbill_ai.columns import TableText

DEFAULT_MODEL = "gemini-3.5-flash-lite"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT_SECONDS = 60  # For one whole call, however slowly the bytes arrive.
MAX_REPLY_BYTES = 1_000_000
MAX_OUTPUT_TOKENS = 2_000  # A field name for each of a few columns, and any thinking.


TEMPORARY_STATUSES = frozenset({429, 500, 502, 503, 504})


class ProviderError(Exception):
    """The model could not be reached or gave no complete answer. Carries no bill text.

    `temporary` says that the same call may work later, so a caller may retry it.
    """

    def __init__(self, message: str, *, temporary: bool = False) -> None:
        super().__init__(message)
        self.temporary = temporary


class Provider(Protocol):
    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        """Return the model's reply, which the caller must treat as untrusted."""
        ...


Transport = Callable[[urllib.request.Request], bytes]


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would send the key and the bill to another address."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def _read(request: urllib.request.Request, deadline: float) -> bytes:
    opener = urllib.request.build_opener(_NoRedirects)
    with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
        reply = b""
        while len(reply) <= MAX_REPLY_BYTES and (chunk := response.read1(65_536)):
            reply += chunk
            if time.monotonic() > deadline:
                raise TimeoutError
        return reply


def _send(request: urllib.request.Request) -> bytes:
    """One call with an overall deadline: a socket timeout alone restarts at each byte."""
    outcome: list[bytes | BaseException] = []
    deadline = time.monotonic() + TIMEOUT_SECONDS

    def work() -> None:
        try:
            outcome.append(_read(request, deadline))
        except BaseException as error:  # Handed to the caller below.
            outcome.append(error)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(TIMEOUT_SECONDS)
    if not outcome:
        raise TimeoutError
    if isinstance(outcome[0], BaseException):
        raise outcome[0]
    return outcome[0]


class Gemini:
    def __init__(self, api_key: str, model: str, transport: Transport = _send) -> None:
        # The HTTP library quotes a header it cannot send, so refuse such a key here.
        if not re.fullmatch(r"[!-~]+", api_key):
            raise ProviderError("The Gemini API key is missing or holds characters it cannot")
        self._api_key = api_key
        self.model = model
        self._url = ENDPOINT.format(model=quote(model, safe=""))
        self._transport = transport

    @classmethod
    def from_env(cls) -> "Gemini":
        # A stray newline would make the HTTP library quote the key in its error.
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise ProviderError("GEMINI_API_KEY is not set")
        return cls(key, os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL)

    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        if not isinstance(document, TableText):
            raise TypeError("Only a prepared question may be sent to a model")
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
        # Failures are raised outside the handler, so that no error is chained: an HTTP
        # error holds the reply, and others can quote the request or its headers.
        failure = None
        temporary = False
        try:
            raw = self._transport(request)
        except urllib.error.HTTPError as error:
            failure = f"Gemini returned HTTP {error.code}"
            temporary = error.code in TEMPORARY_STATUSES
        except (OSError, http.client.HTTPException):  # Timeouts and lost connections.
            failure = "Gemini could not be reached"
            temporary = True
        except ValueError:  # The request itself cannot be sent.
            failure = "Gemini could not be reached"
        if failure:
            raise ProviderError(failure, temporary=temporary)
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
