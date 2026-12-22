"""The real service with a fake model, for test_service.py. Run as a script."""

import os
import time
from collections.abc import Mapping
from typing import Any

from ai_fakes import ColumnModel
from medbill_ai.columns import TableText
from medbill_ai.main import Settings, serve
from medbill_ai.worker import Worker


class StuckModel:
    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        time.sleep(3600)
        raise AssertionError("The test should have stopped this process")


if __name__ == "__main__":
    settings = Settings.from_env(os.environ)
    model = StuckModel() if os.environ.get("STUCK_MODEL") else ColumnModel()
    worker = Worker(
        settings.database_url, settings.samples, model, "fake-model", settings.daily_calls
    )
    serve(settings, worker)
