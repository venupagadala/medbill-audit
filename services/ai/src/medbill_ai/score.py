"""Score the checks on generated samples, taking their bill and EOB as read perfectly.

Usage: python -m medbill_ai.score data/generated/train data/generated/test
Exits with 1 if a planted error is missed or anything else is flagged.
"""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from medbill_contracts.models import Bill, CheckName, Eob

from medbill_ai.audit import RULES_VERSION, run_checks

COLUMNS = ("planted", "found", "missed", "false_alarms", "must_not_flag_hit")


def _identity(check: str, line_ids: list[str], cents: int | None) -> tuple[Any, ...]:
    return check, tuple(sorted(line_ids)), cents


def score_sample(directory: Path, totals: dict[str, Counter[str]]) -> None:
    bill = Bill.model_validate_json((directory / "bill.json").read_bytes())
    path = directory / "eob.json"
    eob = Eob.model_validate_json(path.read_bytes()) if path.exists() else None
    key = json.loads((directory / "expected.json").read_bytes())
    findings = run_checks(bill, eob, [], rows_omitted=False).findings

    wanted = Counter(
        _identity(f["check"], f["lineIds"], f.get("amountCents")) for f in key["findings"]
    )
    got = Counter(_identity(f.check.value, f.lineIds, f.amountCents) for f in findings)
    for column, items in (
        ("planted", wanted),
        ("found", wanted & got),
        ("missed", wanted - got),
        ("false_alarms", got - wanted),
    ):
        for (check, *_), number in items.items():
            totals[check][column] += number
    for valid in key["mustNotFlag"]:
        totals[valid["check"]]["must_not_flag_hit"] += any(
            f.check.value == valid["check"] and set(valid["lineIds"]) <= set(f.lineIds)
            for f in findings
        )


def score(directory: Path) -> tuple[int, dict[str, Counter[str]]]:
    """How many samples the directory holds, and the counts for each check."""
    totals: dict[str, Counter[str]] = {check.value: Counter() for check in CheckName}
    samples = sorted(path.parent for path in directory.glob("*/expected.json"))
    for sample in samples:
        score_sample(sample, totals)
    return len(samples), totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("directories", nargs="+", type=Path, help="sets of generated samples")
    failed = False
    print(f"rules version {RULES_VERSION}")
    for directory in parser.parse_args(argv).directories:
        samples, totals = score(directory)
        if not samples:
            parser.error(f"{directory} holds no samples")
        print(f"\n{directory}: {samples} samples")
        print(f"{'check':18}" + "".join(f"{column:>18}" for column in COLUMNS))
        for check, counts in totals.items():
            print(f"{check:18}" + "".join(f"{counts[column]:>18}" for column in COLUMNS))
            failed |= any(counts[column] for column in COLUMNS[2:])
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
