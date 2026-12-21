from fastapi import FastAPI
from medbill_contracts.models import Health, Status

app = FastAPI(title="medbill-ai", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/healthz")
def healthz() -> Health:
    return Health(status=Status.ok)
