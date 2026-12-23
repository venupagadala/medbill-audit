"""The service: a health check and the wake-up call.

Usage: python -m medbill_ai.main
"""

import hashlib
import hmac
import ipaddress
import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import psycopg
import uvicorn
from fastapi import FastAPI, Header, Response
from fastapi.responses import JSONResponse
from medbill_contracts.models import Error, Health, Status
from psycopg.conninfo import conninfo_to_dict

from medbill_ai.jobs import WrongRole
from medbill_ai.provider import Gemini, ProviderError
from medbill_ai.server import RequestDeadline
from medbill_ai.worker import Worker

MIN_SECRET_LENGTH = 32
# Written in this public repository for local use.
PUBLISHED_SECRETS = (
    "local-wake-secret-not-for-production",
    "local-sweep-secret-not-for-production",
)
PUBLISHED_PASSWORD = "local-ai-password-not-for-production"  # noqa: S105
# libpq reads these as well as the address, and they can change which machine it reaches.
REDIRECTS = ("PGHOSTADDR", "PGSERVICE")
DEFAULT_DAILY_CALLS = 20


class SettingsError(Exception):
    """Names the variable that is wrong, never its value."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    wake_secret: str
    samples: Path
    daily_calls: int
    port: int

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        secret = env.get("AI_WAKE_SECRET", "").strip()
        if not env.get("AI_DATABASE_URL"):
            raise SettingsError("AI_DATABASE_URL is not set")
        if not secret:
            raise SettingsError("AI_WAKE_SECRET is not set")
        for name in REDIRECTS:
            if env.get(name):
                raise SettingsError(
                    f"{name} must not be set; AI_DATABASE_URL says where to connect"
                )
        hosted = _check_database(env["AI_DATABASE_URL"])
        if len(secret) < MIN_SECRET_LENGTH:
            raise SettingsError(f"AI_WAKE_SECRET must be at least {MIN_SECRET_LENGTH} characters")
        if hosted and secret in PUBLISHED_SECRETS:
            raise SettingsError("AI_WAKE_SECRET is a published placeholder; set a random value")
        samples = Path(env.get("SAMPLES_DIR") or "data/samples")
        if not samples.is_dir():
            raise SettingsError("SAMPLES_DIR is not a directory")
        return cls(
            env["AI_DATABASE_URL"],
            secret,
            samples,
            _positive(env, "MODEL_DAILY_CALLS", DEFAULT_DAILY_CALLS),
            _positive(env, "PORT", 8081),
        )


def _positive(env: Mapping[str, str], name: str, default: int) -> int:
    value = env.get(name) or str(default)
    if not (value.isascii() and value.isdigit() and int(value) > 0):
        raise SettingsError(f"{name} must be a whole number above zero")
    return int(value)


def _check_database(url: str) -> bool:
    """Refuse an unsafe address. Returns whether the database is on another machine."""
    try:
        parts = conninfo_to_dict(url)
    except psycopg.ProgrammingError:  # Its message can quote the address, password included.
        raise SettingsError("AI_DATABASE_URL is not a valid connection string") from None
    if "service" in parts:  # A service file can name another machine.
        raise SettingsError("AI_DATABASE_URL must not use a service")
    ports = str(parts.get("port") or "").split(",")
    if any(port and not port.isdigit() for port in ports):  # The parser accepts any text here.
        raise SettingsError("AI_DATABASE_URL is not a valid connection string")
    hosts = [h for key in ("host", "hostaddr") for h in str(parts.get(key) or "").split(",") if h]
    if not hosts:
        raise SettingsError("AI_DATABASE_URL must name a host")
    if all(map(_is_local, hosts)):
        return False
    if parts.get("sslmode") != "verify-full":
        raise SettingsError("AI_DATABASE_URL must use sslmode=verify-full when it is not local")
    certificate = str(parts.get("sslrootcert") or "")
    if certificate not in ("", "system") and not Path(certificate).is_file():
        raise SettingsError("AI_DATABASE_URL names a certificate file that does not exist")
    if parts.get("password") == PUBLISHED_PASSWORD:
        raise SettingsError("AI_DATABASE_URL has a published password; set a random one")
    return True


def _is_local(host: str) -> bool:
    if host == "localhost" or host.startswith("/"):  # A path is a Unix socket.
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def create_app(wake_secret: str, worker: Worker) -> FastAPI:
    app = FastAPI(title="medbill-ai", docs_url=None, redoc_url=None, openapi_url=None)

    # Set by Render. The check after a deployment waits for the new version.
    commit = os.environ.get("RENDER_GIT_COMMIT")

    @app.get("/healthz")
    def healthz(response: Response) -> Health:
        if commit:
            response.headers["X-Commit"] = commit
        return Health(status=Status.ok)

    @app.post("/internal/wake")
    def wake(authorization: Annotated[str, Header()] = "") -> Response:
        scheme, _, token = authorization.partition(" ")
        # Comparing hashes keeps the time independent of the secret's length too.
        if scheme != "Bearer" or not hmac.compare_digest(_hash(token.strip()), _hash(wake_secret)):
            refused = Error(code="unauthorized", message="The secret is missing or wrong.")
            return JSONResponse(refused.model_dump(), status_code=401)
        worker.wake()
        return Response(status_code=202)

    return app


def _hash(text: str) -> bytes:
    return hashlib.sha256(text.encode()).digest()


def serve(settings: Settings, worker: Worker) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    worker.log_model()
    try:
        worker.check_database()
    except WrongRole:
        sys.exit("ai stopped: AI_DATABASE_URL must use a login with only the medbill_ai role")
    app = create_app(settings.wake_secret, worker)
    # The access log would write whatever a stranger puts in an address.
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104
        port=settings.port,
        access_log=False,
        http=RequestDeadline,
    )


def main() -> None:
    try:
        settings = Settings.from_env(os.environ)
        # Code reads most documents alone, so the service is useful without a model.
        provider = Gemini.from_env() if os.environ.get("GEMINI_API_KEY", "").strip() else None
    except (SettingsError, ProviderError) as error:
        sys.exit(f"ai stopped: {error}")
    model = provider.model if provider else None
    worker = Worker(settings.database_url, settings.samples, provider, model, settings.daily_calls)
    serve(settings, worker)


if __name__ == "__main__":
    main()
