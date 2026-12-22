"""Compute the results of the committed samples with the real pipeline, without a model.

A sample that code cannot read completely gets the status needs_review.

Usage: python -m medbill_ai.precompute data/samples
"""

import json
import sys
from pathlib import Path
from typing import Any

from medbill_contracts.models import CaseStatus, DocumentKind, Sample

from medbill_ai import audit, pipeline


def compute(sample: Path) -> dict[str, Any]:
    """What the API saves for a case made from the sample."""
    meta = Sample.model_validate_json((sample / "sample.json").read_text())

    def read(kind: DocumentKind) -> pipeline.Reading:
        return pipeline.read_document(kind, (sample / f"{kind}.pdf").read_bytes(), None)

    kinds = [DocumentKind.bill, DocumentKind.eob] if meta.hasEob else [DocumentKind.bill]
    readings = pipeline.read_all(kinds, read)
    status = pipeline.status_after_reading(readings)
    results: dict[str, Any] = {
        "status": status,
        "pipelineVersion": pipeline.PIPELINE_VERSION,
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
    for meta in sorted(Path(sys.argv[1]).glob("*/sample.json")):
        results = json.dumps(compute(meta.parent), indent=2)
        (meta.parent / "results.json").write_text(results + "\n")


if __name__ == "__main__":
    main()
