import json
import os
import random
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, NamedTuple

import pdfplumber
import pytest
from medbill_contracts.models import Bill, BillLine, Eob, Evidence
from medbill_data.complete import known
from medbill_data.generate import (
    CODES,
    ERRORS,
    RULES,
    _plant_mismatch,
    generate,
    write_sample,
)
from medbill_data.layouts import BILL_CLASSIC, BILL_LAYOUTS, EOB_LAYOUTS, SPLITS, Column, Layout
from medbill_data.patients import POOLS
from medbill_data.render import Page

REPO = Path(__file__).parents[2]
LAYOUTS = {layout.name: layout for layout in (*BILL_LAYOUTS, *EOB_LAYOUTS)}
# Any threshold from 2.5 to 4 times the reference price must give the answer key.
HIGH_PRICE_FACTOR = 3
RARE_SHARE = 0.05


class Generated(NamedTuple):
    path: Path
    split: str
    bill_layout: Layout
    eob_layout: Layout | None
    bill: Bill
    eob: Eob | None
    expected: dict[str, Any]
    identity: dict[str, list[str]]


def load(path: Path, split: str, bill_layout: str, eob_layout: str | None) -> Generated:
    eob = path / "eob.json"
    return Generated(
        path,
        split,
        LAYOUTS[bill_layout],
        LAYOUTS[eob_layout] if eob_layout else None,
        Bill.model_validate_json((path / "bill.json").read_text()),
        Eob.model_validate_json(eob.read_text()) if eob.exists() else None,
        json.loads((path / "expected.json").read_text()),
        json.loads((path / "identity.json").read_text()),
    )


@pytest.fixture(scope="module")
def large_sets(tmp_path_factory: pytest.TempPathFactory) -> list[Generated]:
    """Enough bills per split for rare forms and combinations to occur."""
    return load_sets(tmp_path_factory.mktemp("large"), count=80)


def load_sets(out: Path, count: int) -> list[Generated]:
    loaded = []
    for split in SPLITS:
        generate(out, split, count=count, seed=7)
        manifest = json.loads((out / split / "manifest.json").read_text())
        for entry in manifest["samples"]:
            path = out / split / entry["id"]
            loaded.append(load(path, split, entry["billLayout"], entry["eobLayout"]))
    return loaded


@pytest.fixture(scope="module")
def samples(tmp_path_factory: pytest.TempPathFactory) -> list[Generated]:
    return load_sets(tmp_path_factory.mktemp("sets"), count=16)


def run_cli(out: Path, seed: int, hash_seed: str = "0") -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "medbill_data.generate", "--count", "9", "--split", "test"]
    return subprocess.run(  # noqa: S603
        [*command, "--seed", str(seed), "--out", str(out)],
        env={**os.environ, "PYTHONHASHSEED": hash_seed},
        capture_output=True,
        text=True,
        check=False,
    )


def files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_command_gives_identical_files_for_the_same_seed(tmp_path: Path) -> None:
    for name, seed, hash_seed in (("a", 3, "1"), ("b", 3, "2"), ("c", 4, "1")):
        result = run_cli(tmp_path / name, seed, hash_seed)
        assert result.returncode == 0, result.stderr
    first = files(tmp_path / "a")
    assert first == files(tmp_path / "b")
    assert first != files(tmp_path / "c")
    bills = [name for name in first if name.endswith("bill.pdf")]
    eobs = [name for name in first if name.endswith("eob.pdf")]
    assert len(bills) == 9
    assert 0 < len(eobs) < 9


def test_command_refuses_to_mix_with_an_earlier_set(tmp_path: Path) -> None:
    assert run_cli(tmp_path, 1).returncode == 0
    again = run_cli(tmp_path, 2)
    assert again.returncode == 2
    assert "is not empty" in again.stderr


def test_every_layout_belongs_to_one_split(samples: list[Generated]) -> None:
    assert len(BILL_LAYOUTS) >= 12
    assert len(EOB_LAYOUTS) >= 4
    for layouts in (BILL_LAYOUTS, EOB_LAYOUTS):
        assert {layout.split for layout in layouts} == set(SPLITS)
        # A layout copied into another split under a new name would repeat one of these.
        for key in (
            [layout.name for layout in layouts],
            [layout.title for layout in layouts],
            [tuple((c.key, c.heading) for c in layout.columns) for layout in layouts],
        ):
            assert len(set(key)) == len(layouts)
    used: set[str] = set()
    for sample in samples:
        for layout in (sample.bill_layout, sample.eob_layout):
            if layout:
                assert layout.split == sample.split
                used.add(layout.name)
    assert {layout.name for layout in BILL_LAYOUTS} <= used


def test_no_date_can_be_read_day_first() -> None:
    for layout in LAYOUTS.values():
        printed = layout.day("2026-04-01")
        # A month name, or numbers led by the month (US) or by the year.
        assert re.search("[A-Za-z]{3}", printed) or printed.startswith(("04", "2026")), layout.name


def implied_findings(bill: Bill, eob: Eob | None) -> list[tuple[str, list[str], int | None]]:
    """What the documented meaning of each check says about the documents alone."""
    found: list[tuple[str, list[str], int | None]] = []
    groups = defaultdict(list)
    for line in bill.lines:
        assert line.code
        key = (line.serviceDate, line.serviceTime, line.code, tuple(sorted(line.modifiers or [])))
        units, charge = known(line.units), known(line.chargeCents)
        groups[(*key, units, charge)].append(line)
        price = CODES[line.code]["referencePriceCents"]
        if price and charge > HIGH_PRICE_FACTOR * price * units:
            found.append(("high_price", [line.id], None))
    for group in groups.values():
        if len(group) > 1:
            extra = (len(group) - 1) * known(group[0].chargeCents)
            found.append(("duplicate_charge", sorted(line.id for line in group), extra))
    for rule in RULES:
        for main in bill.lines:
            for other in bill.lines:
                if (
                    (main.code, other.code) == (rule["code"], rule["includes"])
                    and main.serviceDate == other.serviceDate
                    and known(main.serviceDate).isoformat() >= rule["effectiveFrom"]
                    and not (rule["modifierAllowed"] and (main.modifiers or other.modifiers))
                ):
                    ids = sorted([main.id, other.id])
                    found.append(("code_conflict", ids, known(other.chargeCents)))
    if eob:
        difference = known(bill.totals.patientDueCents) - known(eob.patientOwesCents)
        if difference > 0:
            found.append(("eob_mismatch", [], difference))
    return found


def test_answer_key_matches_the_documents(samples: list[Generated]) -> None:
    for sample in samples:
        listed = [
            (f["check"], sorted(f["lineIds"]), f.get("amountCents"))
            for f in sample.expected["findings"]
        ]
        assert sorted(listed, key=str) == sorted(
            implied_findings(sample.bill, sample.eob), key=str
        ), sample.path.name
    for split in SPLITS:
        planted = {f["check"] for s in samples if s.split == split for f in s.expected["findings"]}
        assert planted == set(ERRORS), split


def test_errors_are_planted_on_lines_with_modifiers_and_units(large_sets: list[Generated]) -> None:
    seen = set()
    for sample in large_sets:
        lines = {line.id: line for line in sample.bill.lines}
        for finding in sample.expected["findings"]:
            planted = [lines[i] for i in finding["lineIds"]]
            if any(line.modifiers for line in planted):
                seen.add((sample.split, finding["check"], "modifier"))
            if any(known(line.units) > 1 for line in planted):
                seen.add((sample.split, finding["check"], "units"))
    checks = ("duplicate_charge", "code_conflict", "high_price")
    assert seen == {(s, c, f) for s in SPLITS for c in checks for f in ("modifier", "units")}


def test_every_modifier_case_of_a_code_pair_occurs(large_sets: list[Generated]) -> None:
    rules = {frozenset((rule["code"], rule["includes"])): rule for rule in RULES}
    seen = set()
    for sample in large_sets:
        lines = {line.id: line for line in sample.bill.lines}
        for part in ("findings", "mustNotFlag"):
            for case in sample.expected[part]:
                if case["check"] != "code_conflict":
                    continue
                pair = {lines[i].code: lines[i] for i in case["lineIds"]}
                rule = rules[frozenset(known(code) for code in pair)]
                marked = tuple(bool(pair[rule[key]].modifiers) for key in ("code", "includes"))
                seen.add((rule["modifierAllowed"], part, marked))
    none, first, second, both = (False, False), (True, False), (False, True), (True, True)
    assert seen == {
        (True, "findings", none),
        *((True, "mustNotFlag", marked) for marked in (first, second, both)),
        *((False, "findings", marked) for marked in (none, first, second, both)),
    }


def line_features(line: BillLine, position: int, count: int) -> dict[str, object]:
    charge = known(line.chargeCents)
    return {
        "units": line.units,
        "modifier": bool(line.modifiers),
        "code": line.code,
        "time": line.serviceTime is not None,
        "whole dollars": charge % 100 == 0,
        "whole quarters": charge % 25 == 0,
        "third of the bill": 3 * position // count,
    }


def test_no_feature_outside_its_definition_gives_a_planted_error_away(
    large_sets: list[Generated],
) -> None:
    planted: dict[str, list[dict[str, object]]] = defaultdict(list)
    # The innocent lines that each kind of error could be mistaken for.
    peers: dict[str, list[dict[str, object]]] = defaultdict(list)
    for sample in large_sets:
        flagged = {
            i: finding["check"]
            for finding in sample.expected["findings"]
            for i in finding["lineIds"]
        }
        cases = {i: c["check"] for c in sample.expected["mustNotFlag"] for i in c["lineIds"]}
        for position, line in enumerate(sample.bill.lines):
            features = line_features(line, position, len(sample.bill.lines))
            if line.id in flagged:
                planted[flagged[line.id]].append(features)
            elif line.id not in cases:
                peers["high_price"].append(features)
            elif cases[line.id] == "duplicate_charge":
                peers["duplicate_charge"].append(features)
            else:
                peers["code_conflict"].append(features)
    # What each definition speaks about, so may differ from innocent lines.
    defined: dict[str, set[str]] = {
        "duplicate_charge": set(),
        "high_price": set(),
        "code_conflict": {"code", "modifier"},
    }
    assert set(planted) == set(defined)
    for check, excluded in defined.items():
        for name in planted[check][0].keys() - excluded:
            wanted = Counter(features[name] for features in planted[check])
            innocent = Counter(features[name] for features in peers[check])
            for value, count in wanted.items():
                share = count / len(planted[check])
                # A value this rare among planted lines can be missing elsewhere by chance.
                if share < RARE_SHARE:
                    continue
                assert innocent[value] / len(peers[check]) >= share / 5, (check, name, value)


def test_a_tiny_bill_can_still_hold_a_mismatch() -> None:
    totals = {"insurancePaidCents": 0, "adjustmentsCents": 900, "patientDueCents": 100}
    finding = _plant_mismatch(random.Random(1), totals)  # noqa: S311
    assert 0 < finding["amountCents"] <= 900
    assert totals["patientDueCents"] == 100 + finding["amountCents"]
    assert totals["adjustmentsCents"] == 900 - finding["amountCents"]


def has_mismatch(sample: Generated) -> bool:
    return any(f["check"] == "eob_mismatch" for f in sample.expected["findings"])


def test_a_mismatch_cannot_be_told_from_the_bill_alone(large_sets: list[Generated]) -> None:
    bills = [s for s in large_sets if s.bill.lines]
    labels = [has_mismatch(s) for s in bills]
    ratios = defaultdict(list)
    for sample in bills:
        totals = sample.bill.totals
        charges, due = known(totals.chargesCents), known(totals.patientDueCents)
        adjustments = known(totals.adjustmentsCents)
        paid = known(totals.insurancePaidCents)
        ratios["paid / allowed"].append(paid / max(charges - adjustments, 1))
        ratios["paid / charges"].append(paid / charges)
        ratios["adjustments / charges"].append(adjustments / charges)
        ratios["due / charges"].append(due / charges)
    # Guessing "no mismatch" every time is right this often.
    base = labels.count(False) / len(labels)
    for name, values in ratios.items():
        for threshold in values:
            right = sum((v < threshold) == m for v, m in zip(values, labels, strict=True))
            assert max(right, len(labels) - right) / len(labels) < base + 0.1, name


def treatments(eob: Eob) -> set[str]:
    """The ways the plan treated the lines of one claim, read from the EOB alone."""
    found = set()
    flat: dict[int, set[int]] = defaultdict(set)
    for line in eob.lines:
        allowed, paid = known(line.allowedCents), known(line.planPaidCents)
        owes = known(line.patientOwesCents)
        if allowed == 0:
            found.add("denied")
        elif paid == 0:
            found.add("deductible")
        elif owes == 0:
            found.add("fully_paid")
        elif owes % 500 == 0:
            flat[owes].add(allowed)
        elif any(owes == allowed * rate // 100 for rate in (10, 20, 30, 40, 50)):
            found.add("percentage")
    # A copay is the same amount on lines with different allowed amounts.
    if any(len(amounts) > 1 for amounts in flat.values()):
        found.add("copay")
    return found


def test_clean_claims_are_paid_in_every_way(large_sets: list[Generated]) -> None:
    for split in SPLITS:
        clean = [s.eob for s in large_sets if s.split == split and s.eob and not has_mismatch(s)]
        found = set().union(*(treatments(eob) for eob in clean))
        assert found == {"percentage", "copay", "deductible", "fully_paid", "denied"}, split


def test_sets_hold_clean_bills_and_valid_cases(samples: list[Generated]) -> None:
    assert any(s.bill.lines and not s.expected["findings"] for s in samples)
    reasons = set()
    for sample in samples:
        flagged = {(f["check"], i) for f in sample.expected["findings"] for i in f["lineIds"]}
        lines = {line.id: line for line in sample.bill.lines}
        for case in sample.expected["mustNotFlag"]:
            assert not {(case["check"], i) for i in case["lineIds"]} & flagged
            first, second = (lines[i] for i in case["lineIds"])
            if case["check"] == "duplicate_charge":
                repeated = [
                    tuple(map(known, (line.serviceDate, line.code, line.units, line.chargeCents)))
                    for line in (first, second)
                ]
                assert repeated[0] == repeated[1]
                told_apart = "modifier" if first.modifiers != second.modifiers else "time"
                reasons.add(told_apart)
            else:
                reasons.add(case["check"])
    assert reasons == {"modifier", "time", "code_conflict"}


def test_some_bills_have_no_line_items(samples: list[Generated]) -> None:
    summaries = [s for s in samples if not s.bill.lines]
    assert {s.split for s in summaries} == set(SPLITS)
    for sample in summaries:
        assert sample.expected == {"findings": [], "mustNotFlag": []}
        assert known(sample.bill.totals.patientDueCents) > 0


def page_texts(path: Path) -> list[str]:
    with pdfplumber.open(path) as document:
        return [page.extract_text() for page in document.pages]


def test_identity_is_printed_but_never_in_the_json(samples: list[Generated]) -> None:
    for sample in samples:
        printed = "\n".join(
            text for pdf in sorted(sample.path.glob("*.pdf")) for text in page_texts(pdf)
        )
        data = "".join(
            (sample.path / name).read_text()
            for name in ("bill.json", "eob.json", "expected.json")
            if (sample.path / name).exists()
        )
        assert set(sample.identity) == {"names", "addressLines", "birthDates", "memberNumbers"}
        for values in sample.identity.values():
            assert values
            for value in values:
                assert value in printed, (sample.path.name, value)
                assert value not in data, (sample.path.name, value)


def test_splits_share_no_identity(large_sets: list[Generated]) -> None:
    for field in range(len(POOLS["training"])):
        values = [set(POOLS[split][field]) for split in SPLITS]
        assert len(set.union(*values)) == sum(map(len, values))
    seen: dict[str, set[str]] = {split: set() for split in SPLITS}
    for sample in large_sets:
        printed = [*sample.identity["names"], *sample.identity["addressLines"]]
        # Numbers and initials are random, so compare the words that come from the pools.
        for word in re.findall(r"[A-Za-z'-]{4,}", " ".join(printed)):
            seen[sample.split].add(word)
    shared_forms = {"Apt", "Unit", "Suite", "Test", "Sample", "North", "City", "West", "Port"}
    shared_forms |= {"Way", "Lane", "Road", "Court", "Drive", "Street", "Springs", "Falls"}
    for first, second in (("training", "validation"), ("training", "test"), ("validation", "test")):
        assert not (seen[first] & seen[second]) - shared_forms, (first, second)


def test_names_and_addresses_take_varied_forms(large_sets: list[Generated]) -> None:
    forms = {
        "middle initial": r" [A-Z]\.",
        "hyphen": r"[a-z]-[A-Z]",
        "apostrophe": r"[A-Z]'[A-Z]",
        "suffix": r"Jr\.|Sr\.|III",
        "apartment line": r"^(Apt|Unit|Suite) ",
        "ZIP+4": r"ZZ \d{5}-\d{4}$",
    }
    for split in SPLITS:
        printed = [
            value
            for sample in large_sets
            if sample.split == split
            for value in (*sample.identity["names"], *sample.identity["addressLines"])
        ]
        for form, pattern in forms.items():
            assert any(re.search(pattern, value) for value in printed), (split, form)


def test_nothing_is_printed_outside_the_margins(large_sets: list[Generated]) -> None:
    patient_right = [s for s in large_sets if s.bill_layout.header == "patient_right"]
    for sample in patient_right:
        with pdfplumber.open(sample.path / "bill.pdf") as document:
            page = document.pages[0]
            assert max(char["x1"] for char in page.chars) <= page.width - 39, sample.path.name


def check_evidence(sample: Generated) -> None:
    def assert_boxes(path: Path, wanted: list[tuple[Evidence, list[str]]]) -> None:
        with pdfplumber.open(path) as document:
            for evidence, values in wanted:
                box = evidence.box
                page = document.pages[evidence.page - 1]
                # Only text wholly inside the box counts.
                text = page.within_bbox((box.x0, box.y0, box.x1, box.y1)).extract_text()
                for value in values:
                    assert value in text, (path, value, text)

    def assert_apart(boxes: list[Evidence]) -> None:
        ordered = sorted(boxes, key=lambda e: (e.page, e.box.y0))
        for above, below in zip(ordered, ordered[1:], strict=False):
            assert above.page < below.page or above.box.y1 <= below.box.y0

    layout = sample.bill_layout
    totals = sample.bill.totals
    assert totals.patientDueEvidence
    wanted = [(totals.patientDueEvidence, [layout.money(known(totals.patientDueCents))])]
    for line in sample.bill.lines:
        values = [known(line.description), layout.money(known(line.chargeCents))]
        values += [
            str(known(line.units)),
            layout.day(known(line.serviceDate).isoformat()),
            known(line.code),
            *(line.modifiers or []),
        ]
        if line.serviceTime:
            values.append(layout.clock(line.serviceTime))
        wanted.append((line.evidence, values))
    assert_boxes(sample.path / "bill.pdf", wanted)
    assert_apart([line.evidence for line in sample.bill.lines])

    if sample.eob:
        eob_layout = sample.eob_layout
        assert eob_layout and sample.eob.patientOwesEvidence
        owes = eob_layout.money(known(sample.eob.patientOwesCents))
        wanted = [(sample.eob.patientOwesEvidence, [owes])]
        for item in sample.eob.lines:
            values = [known(item.description), eob_layout.day(known(item.serviceDate).isoformat())]
            values += [
                eob_layout.money(known(item.billedCents)),
                eob_layout.money(known(item.patientOwesCents)),
            ]
            wanted.append((item.evidence, values))
        assert_boxes(sample.path / "eob.pdf", wanted)
        assert_apart([item.evidence for item in sample.eob.lines])


def test_evidence_contains_its_value(samples: list[Generated]) -> None:
    for sample in samples:
        check_evidence(sample)


@pytest.mark.parametrize("number", range(len(BILL_LAYOUTS)), ids=lambda n: BILL_LAYOUTS[n].name)
def test_evidence_on_every_layout_across_pages(tmp_path: Path, number: int) -> None:
    bill_layout = BILL_LAYOUTS[number]
    eob_layout = EOB_LAYOUTS[number % len(EOB_LAYOUTS)]
    path = tmp_path / "long"
    rng = random.Random(number)  # noqa: S311
    errors = ("eob_mismatch",)  # guarantees an EOB
    write_sample(path, rng, bill_layout, eob_layout, errors, long=True)
    sample = load(path, bill_layout.split, bill_layout.name, eob_layout.name)
    assert max(line.evidence.page for line in sample.bill.lines) > 1
    check_evidence(sample)


def test_totals_add_up_unless_a_mismatch_is_planted(samples: list[Generated]) -> None:
    for sample in samples:
        totals = sample.bill.totals
        charges, due = known(totals.chargesCents), known(totals.patientDueCents)
        if sample.bill.lines:
            assert sum(known(line.chargeCents) for line in sample.bill.lines) == charges
        credits = (totals.adjustmentsCents or 0) + (totals.insurancePaidCents or 0)
        assert charges - credits == due
        if not sample.eob:
            continue
        for line in sample.eob.lines:
            assert known(line.allowedCents) - known(line.planPaidCents) == line.patientOwesCents
        owes = known(sample.eob.patientOwesCents)
        assert sum(known(line.patientOwesCents) for line in sample.eob.lines) == owes
        planted = sum(
            f["amountCents"] for f in sample.expected["findings"] if f["check"] == "eob_mismatch"
        )
        assert due - owes == planted


def test_only_fictional_codes_and_every_page_says_so(samples: list[Generated]) -> None:
    for sample in samples:
        for line in sample.bill.lines:
            assert line.code in CODES
            assert set(line.modifiers or []) <= {"M1", "M2"}
        for pdf in sample.path.glob("*.pdf"):
            for text in page_texts(pdf):
                assert "Fictional sample." in text, pdf


def test_overlapping_columns_are_refused(tmp_path: Path) -> None:
    page = Page(tmp_path / "x.pdf", "bill", BILL_CLASSIC)
    columns = (Column("a", "A", 40), Column("b", "B", 60))
    with pytest.raises(ValueError, match="columns overlap"):
        page.row(columns, ["a long value", "another"])


def test_generated_sets_are_not_committed() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "-q", "data/generated/test/manifest.json"],  # noqa: S607
        cwd=REPO,
        check=False,
    )
    assert result.returncode == 0
