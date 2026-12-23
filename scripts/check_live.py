"""Check a deployment: headers, refused uploads and the main path, from a cold start.

Usage: WEB_URL=... API_URL=... AI_URL=... [COMMIT=sha] [PROBE_LIMIT=1] python3 scripts/check_live.py

It needs only the public addresses and no secret, and deletes the one case it makes.
With COMMIT it first waits until all three services run that commit. With
PROBE_LIMIT=1 it also measures the limit on sessions. Only the
standard library is used, so that nothing has to be installed to run it.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from email.message import Message
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

# A sleeping free service takes about a minute to answer its first request.
REQUEST_SECONDS = 120
# After a push the host still has to build the new version.
DEPLOY_SECONDS = 20 * 60
WAKE_SECONDS = 5 * 60
PDF = b"%PDF-1.7\n%%EOF\n"
# The API allows 10 an hour, and the check has made one before it measures.
MOST_SESSIONS_PER_VISITOR = 10


class CheckFailed(Exception):
    pass


@dataclass(frozen=True)
class Target:
    web: str
    api: str
    ai: str
    commit: str = ""


@dataclass(frozen=True)
class Answer:
    status: int
    headers: Message
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)


def require(condition: object, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


def send(method: str, url: str, body: bytes | None = None, **headers: str) -> Answer:
    named = {name.replace("_", "-"): value for name, value in headers.items()}
    request = Request(url, data=body, method=method, headers=named)  # noqa: S310
    try:
        with urlopen(request, timeout=REQUEST_SECONDS) as response:  # noqa: S310
            return Answer(response.status, response.headers, response.read())
    except HTTPError as error:
        return Answer(error.code, error.headers, error.read())


def wake(url: str, commit: str, deadline: float, pause: float) -> None:
    """Wait until `url` answers, running `commit` if one is named."""
    while True:
        try:
            answer = send("GET", url)
            if answer.status == 200 and (not commit or answer.headers["X-Commit"] == commit):
                return
        except (URLError, OSError):  # Refused or timed out while starting.
            pass
        require(time.monotonic() < deadline, f"{url} did not answer with the expected version")
        time.sleep(pause)


def check_headers(target: Target) -> None:
    page = send("GET", target.web + "/")
    script = re.search(rb"/_next/static/[^\"']+\.js", page.body)
    require(script, "The home page names no script")
    assert script  # noqa: S101
    paths = ["/", "/nothing-here", script[0].decode(), "/favicon.ico"]
    for path in paths:
        headers = send("GET", target.web + path).headers
        require(headers["Strict-Transport-Security"], f"{path}: no Strict-Transport-Security")
        require(
            "default-src 'none'" in (headers["Content-Security-Policy"] or ""),
            f"{path}: no Content-Security-Policy",
        )
    # A wrong API_URL on the web host would otherwise show only in a browser.
    require(
        target.api in page.headers["Content-Security-Policy"],
        "The web app's Content-Security-Policy does not allow the API",
    )


def check_uploads_are_refused(target: Target, api: Any) -> None:
    form = (
        b'--x\r\nContent-Disposition: form-data; name="file"; filename="bill.pdf"\r\n'
        b"Content-Type: application/pdf\r\n\r\n" + PDF + b"\r\n--x--\r\n"
    )
    case = "/v1/cases/00000000-0000-4000-8000-000000000000"
    attempts = [
        ("POST", "/v1/cases", form, "multipart/form-data; boundary=x"),
        ("POST", "/v1/cases", b'{"sampleId": "er-001", "file": "JVBERi0="}', "application/json"),
        ("POST", "/v1/cases", PDF, "application/pdf"),
        ("PUT", f"{case}/documents/bill", PDF, "application/pdf"),
        ("POST", "/v1/documents", PDF, "application/pdf"),
        ("POST", "/v1/uploads", PDF, "application/pdf"),
    ]
    for method, path, body, kind in attempts:
        status = api(method, path, body, Content_Type=kind).status
        require(status in (400, 404, 405, 415), f"An upload got {status}: {method} {path}")
    require(api("GET", "/v1/cases").json()["cases"] == [], "A refused upload made a case")


def check_main_path(api: Any, deadline: float, pause: float) -> None:
    samples = api("GET", "/v1/samples").json()["samples"]
    require(samples, "There are no samples")
    created = api(
        "POST",
        "/v1/cases",
        json.dumps({"sampleId": samples[0]["id"]}).encode(),
        Content_Type="application/json",
    )
    require(created.status == 201, f"Creating a case got {created.status}")
    path = f"/v1/cases/{created.json()['id']}"
    try:
        while (status := (detail := api("GET", path).json())["case"]["status"]) != "ready":
            require(status != "failed", "The case failed")
            require(time.monotonic() < deadline, f"The case stayed {status}")
            time.sleep(pause)
        require(detail["audit"]["findings"], "The sample has no findings")
        bill = api("GET", f"{path}/documents/bill")
        require(bill.body.startswith(b"%PDF"), "The bill could not be read")
    finally:
        require(api("DELETE", path).status == 204, "The case could not be deleted")


def check_internal_routes(target: Target) -> None:
    for url in (target.ai + "/internal/wake", target.api + "/internal/sweep"):
        require(send("POST", url).status == 401, f"{url} answered without its secret")
    # The limit on sessions trusts CF-Connecting-IP. Cloudflare, in front of
    # Render, refuses a request that brings its own.
    if urlsplit(target.api).hostname.endswith(".onrender.com"):  # type: ignore[union-attr]
        forged = send("GET", target.api + "/healthz", CF_Connecting_IP="203.0.113.1")
        require(forged.status == 403, "A forged CF-Connecting-IP header was not refused")


def check_session_limit(target: Target) -> None:
    """Measure the limit for one visitor against the host's real proxies.

    Each request names a different address in the headers a caller can write. If
    any of them were believed, none would be refused. This uses up this machine's
    sessions for an hour and some of the day's total, so it runs only when asked.
    """
    for attempt in range(MOST_SESSIONS_PER_VISITOR):
        address = f"198.51.100.{attempt + 1}"
        status = send(
            "POST",
            target.api + "/v1/sessions",
            X_Forwarded_For=address,
            X_Real_IP=address,
            True_Client_IP=address,
        ).status
        if status == 429:
            return
        require(status == 201, f"Creating a session got {status}")
    raise CheckFailed("The session limit for one visitor was never reached")


def run(
    target: Target,
    wait_seconds: float | None = None,
    pause_seconds: float = 5,
    probe_limit: bool = False,
) -> None:
    wait = wait_seconds or (DEPLOY_SECONDS if target.commit else WAKE_SECONDS)
    deadline = time.monotonic() + wait
    for url in (target.web + "/", target.api + "/healthz", target.ai + "/healthz"):
        wake(url, target.commit, deadline, pause_seconds)
    print("ok: all three services answer")
    check_headers(target)
    print("ok: security headers")
    check_internal_routes(target)
    print("ok: internal routes are closed")

    session = send("POST", target.api + "/v1/sessions", Origin=target.web)
    require(session.status == 201, f"Creating a session got {session.status}")
    require(
        session.headers["Access-Control-Allow-Origin"] == target.web,
        "The API does not allow the web app's origin",
    )
    token = session.json()["token"]

    def api(method: str, path: str, body: bytes | None = None, **headers: str) -> Answer:
        return send(
            method,
            target.api + path,
            body,
            Origin=target.web,
            Authorization=f"Bearer {token}",
            **headers,
        )

    check_uploads_are_refused(target, api)
    print("ok: uploads are refused")
    check_main_path(api, time.monotonic() + wait, pause_seconds)
    print("ok: the sample can be opened, read and deleted")
    if probe_limit:
        check_session_limit(target)
        print("ok: one visitor's sessions are limited, whatever the headers say")


def main() -> None:
    addresses = {
        name: os.environ.get(name, "").rstrip("/") for name in ("WEB_URL", "API_URL", "AI_URL")
    }
    for name, value in addresses.items():
        if not value:
            sys.exit(f"{name} is not set")
    web, api, ai = addresses.values()
    try:
        target = Target(web, api, ai, os.environ.get("COMMIT", ""))
        run(target, probe_limit=os.environ.get("PROBE_LIMIT") == "1")
    except CheckFailed as error:
        sys.exit(f"failed: {error}")


if __name__ == "__main__":
    main()
