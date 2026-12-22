"""Compute the results of the committed samples with the real pipeline.

Model replies are read from files, so this needs no key and makes no model call.

Usage: python -m medbill_ai.precompute data/samples services/ai/tests/responses
"""

import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from medbill_contracts.models import CaseStatus, DocumentKind, Sample

from medbill_ai import audit, pipeline
from medbill_ai.table import TableText


@dataclass(frozen=True)
class SavedReply:
    text: str

    def complete(self, instructions: str, document: TableText, schema: Mapping[str, Any]) -> str:
        return self.text


def compute(sample: Path, replies: Path) -> dict[str, Any]:
    """What the API saves for a case made from the sample."""
    meta = Sample.model_validate_json((sample / "sample.json").read_text())
    source = json.loads((replies / f"{meta.id}.json").read_text())
    if source["promptVersion"] != pipeline.PROMPT_VERSION:
        raise ValueError(f"{meta.id}: the saved model replies are for another prompt")

    def read(kind: DocumentKind) -> pipeline.Reading:
        reply = SavedReply((replies / f"{meta.id}-{kind}.json").read_text())
        return pipeline.read_document(kind, (sample / f"{kind}.pdf").read_bytes(), reply)

    kinds = [DocumentKind.bill, DocumentKind.eob] if meta.hasEob else [DocumentKind.bill]
    readings = pipeline.read_all(kinds, read)
    status = pipeline.status_after_reading(readings)
    results: dict[str, Any] = {
        "status": status,
        "pipelineVersion": pipeline.PIPELINE_VERSION,
        "modelVersion": source["model"],
        "promptVersion": source["promptVersion"],
        "rulesVersion": audit.RULES_VERSION,
        "extractions": [
            {
                "kind": kind,
                "data": reading.data.model_dump(mode="json", exclude_none=True),
                "unclearFields": [
                    field.model_dump(mode="json", exclude_none=True) for field in reading.unclear
                ],
            }
            for kind, reading in readings.items()
        ],
    }
    if status is CaseStatus.checking:
        results["status"] = CaseStatus.ready
        results["audit"] = pipeline.check(readings).model_dump(mode="json", exclude_none=True)
    return results


def main() -> None:
    samples, replies = map(Path, sys.argv[1:])
    for meta in sorted(samples.glob("*/sample.json")):
        results = json.dumps(compute(meta.parent, replies), indent=2)
        (meta.parent / "results.json").write_text(results + "\n")


if __name__ == "__main__":
    main()
