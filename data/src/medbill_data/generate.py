"""Generate synthetic bills and EOBs with planted errors and answer keys.

Usage: python -m medbill_data.generate --count 100 --split test --seed 1

The same arguments always give identical files. The definitions of each planted error and of
each valid case are in the functions below.
"""

import argparse
import json
import random
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from medbill_data.layouts import BILL_LAYOUTS, EOB_LAYOUTS, SPLITS, Layout
from medbill_data.patients import POOLS, Patient, patient
from medbill_data.render import printed_name, render_bill, render_eob, write_documents

DATA = Path(__file__).parents[2]
CODESET = DATA / "codeset"
CODES = {
    entry["code"]: entry for entry in json.loads((CODESET / "codes.json").read_text())["codes"]
}
RULES = json.loads((CODESET / "conflicts.json").read_text())["conflicts"]

# Charges as a multiple of reference price times units. The gap between the two ranges is
# deliberate: any high-price threshold from 2.5 to 4 gives the same answers.
NORMAL_PRICE = (1.1, 2.5)
HIGH_PRICE = (4.0, 8.0)

ERRORS = ("duplicate_charge", "code_conflict", "high_price", "eob_mismatch")
# Every run of this many bills holds each scenario once.
SCENARIOS: tuple[tuple[str, ...] | None, ...] = (
    ("duplicate_charge",),
    ("code_conflict",),
    ("high_price",),
    ("eob_mismatch",),
    ERRORS,
    (),  # clean
    (),  # clean
    None,  # no line items
)
LONG_BILL_SHARE = 0.2
MODIFIERS = ("M1", "M2")
# How a plan can treat a line, with how common each is relative to the others.
TREATMENTS = {"percentage": 1.0, "copay": 1.0, "deductible": 1.0, "fully_paid": 1.0, "denied": 0.3}
# Every line starts with these odds of a modifier, so that carrying one says nothing by itself.
MODIFIER_SHARE = 0.3
# Which of the two codes of a rule carry a modifier: (first code, included code).
PLACEMENTS = ((False, False), (True, False), (False, True), (True, True))
EOB_SHARE = 0.5

Line = dict[str, Any]
Share = tuple[int, int, int]  # allowed, plan paid and patient share of one charge


class _Builder:
    """Lines of one bill. A code appears once per day unless a case says otherwise."""

    def __init__(self, rng: random.Random, dates: list[str], timed: bool) -> None:
        self.rng = rng
        self.dates = dates
        self.timed = timed
        self.lines: list[Line] = []
        self.findings: list[tuple[str, list[Line], int | None]] = []
        self.must_not_flag: list[tuple[str, list[Line], str]] = []

    def free(self, code: str, day: str) -> bool:
        """True if adding the code on that day creates no repeat and no conflict."""
        present = {line["code"] for line in self.lines if line["serviceDate"] == day}
        clashes = any(
            {code, other} == {rule["code"], rule["includes"]} for rule in RULES for other in present
        )
        return code not in present and not clashes

    def pick(self, codes: Sequence[str]) -> tuple[str, str] | None:
        options = [(code, day) for day in self.dates for code in codes if self.free(code, day)]
        return self.rng.choice(options) if options else None

    def time(self) -> str:
        return f"{self.rng.randrange(6, 23):02d}:{self.rng.randrange(0, 60, 5):02d}"

    def units(self, code: str) -> int:
        """Up to three units, never more than a day allows."""
        return self.rng.randrange(1, min(CODES[code]["maxUnitsPerDay"] or 1, 3) + 1)

    def mark(self, line: Line, marked: bool) -> None:
        line.pop("modifiers", None)
        if marked:
            line["modifiers"] = [self.rng.choice(MODIFIERS)]

    def add(self, code: str, day: str, multiple: tuple[float, float] = NORMAL_PRICE) -> Line:
        units = self.units(code)
        price = CODES[code]["referencePriceCents"]
        charge = (
            self.rng.randrange(2000, 20000, 25)
            if price is None
            else round(price * units * self.rng.uniform(*multiple))
        )
        line: Line = {
            "serviceDate": day,
            "code": code,
            "description": CODES[code]["description"],
            "units": units,
            "chargeCents": charge,
        }
        if self.timed:
            line["serviceTime"] = self.time()
        self.mark(line, self.rng.random() < MODIFIER_SHARE)
        self.lines.append(line)
        return line

    def copy(self, line: Line) -> Line:
        twin = dict(line)
        self.lines.append(twin)
        return twin

    def duplicate_charge(self) -> None:
        """An exact repeat: same day, time, code, modifiers, units and charge."""
        choice = self.pick(list(CODES))
        assert choice  # noqa: S101 - planted first, while every code is free
        line = self.add(*choice)
        self.findings.append(("duplicate_charge", [line, self.copy(line)], line["chargeCents"]))

    def high_price(self) -> None:
        choice = self.pick([c for c, entry in CODES.items() if entry["referencePriceCents"]])
        assert choice  # noqa: S101
        line = self.add(*choice, HIGH_PRICE)
        self.findings.append(("high_price", [line], None))

    def pair(self, rules: list[dict[str, Any]]) -> tuple[dict[str, Any], Line, Line] | None:
        options = [
            (rule, day)
            for rule in rules
            for day in self.dates
            if day >= rule["effectiveFrom"]
            and self.free(rule["code"], day)
            and self.free(rule["includes"], day)
        ]
        if not options:
            return None
        rule, day = self.rng.choice(options)
        return rule, self.add(rule["code"], day), self.add(rule["includes"], day)

    def place(self, pair: tuple[Line, Line], choices: Sequence[tuple[bool, bool]]) -> None:
        for line, marked in zip(pair, self.rng.choice(choices), strict=True):
            self.mark(line, marked)

    def code_conflict(self) -> None:
        """Both codes of a rule on one day, with nothing that excuses them.

        Where a rule allows a modifier, M1 or M2 on either line excuses the pair. Where it does
        not, no modifier does.
        """
        found = self.pair(RULES)
        assert found  # noqa: S101
        rule, main, included = found
        self.place((main, included), PLACEMENTS[:1] if rule["modifierAllowed"] else PLACEMENTS)
        self.findings.append(("code_conflict", [main, included], included["chargeCents"]))

    def allowed_pair(self) -> None:
        found = self.pair([rule for rule in RULES if rule["modifierAllowed"]])
        if found:
            _, main, included = found
            self.place((main, included), PLACEMENTS[1:])
            reason = "A modifier allows both codes."
            self.must_not_flag.append(("code_conflict", [main, included], reason))

    def valid_repeat(self) -> None:
        """Same day, code, units and charge, told apart by the modifiers or by the time."""
        choice = self.pick(list(CODES))
        if not choice:
            return
        line = self.add(*choice)
        twin = self.copy(line)
        by_time = self.timed and self.rng.random() < 0.4
        if by_time:
            reason = "Performed at different times."
        else:
            others = [m for m in ([], *([m] for m in MODIFIERS)) if m != line.get("modifiers", [])]
            twin.pop("modifiers", None)
            if modifiers := self.rng.choice(others):
                twin["modifiers"] = modifiers
            reason = "Different modifiers mark separate services."
        if by_time or (self.timed and self.rng.random() < 0.5):
            while twin["serviceTime"] == line["serviceTime"]:
                twin["serviceTime"] = self.time()
        self.must_not_flag.append(("duplicate_charge", [line, twin], reason))

    def fill(self) -> None:
        for day in self.dates:
            codes = list(CODES)
            self.rng.shuffle(codes)
            wanted = self.rng.randrange(7, 10) if len(self.dates) > 2 else self.rng.randrange(3, 7)
            for code in codes:
                if sum(line["serviceDate"] == day for line in self.lines) >= wanted:
                    break
                if self.free(code, day):
                    self.add(code, day)


def _ordered(rng: random.Random, lines: list[Line], layout: Layout) -> list[Line]:
    """Printed order: by day, or by department when the layout groups that way."""
    rng.shuffle(lines)
    if layout.group == "department":
        return sorted(lines, key=lambda line: (line["code"][5], line["serviceDate"]))
    return sorted(lines, key=lambda line: (line["serviceDate"], line.get("serviceTime", "")))


def _insure(rng: random.Random, lines: list[Line]) -> list[Share]:
    """How the plan treats each line.

    Terms and the mix of treatments differ from bill to bill, so the bill's own totals do not
    show what the plan should have paid.
    """
    weights = [rng.random() ** 2 * scale for scale in TREATMENTS.values()]
    coinsurance = rng.choice((10, 20, 30, 40, 50))
    copay = rng.randrange(1500, 10001, 500)
    treatments = rng.choices(list(TREATMENTS), weights, k=len(lines))
    # So that every bill asks the patient for something.
    treatments[rng.randrange(len(lines))] = "deductible"
    shares = []
    for line, treatment in zip(lines, treatments, strict=True):
        allowed = round(line["chargeCents"] * rng.uniform(0.55, 0.85))
        if treatment == "denied":
            allowed = 0
        owes = {
            "percentage": allowed * coinsurance // 100,
            "copay": min(copay, allowed),
            "deductible": allowed,
            "fully_paid": 0,
            "denied": 0,
        }[treatment]
        shares.append((allowed, allowed - owes, owes))
    return shares


def _plan_lines(
    rng: random.Random, layout: Layout, errors: tuple[str, ...] | None, long: bool
) -> _Builder:
    """The services of one bill in printed order, with its planted errors and valid cases."""
    first = date(2026, 1, 5) + timedelta(days=rng.randrange(270))
    days = rng.randrange(6, 10) if long else rng.choice([1, 1, 1, 2])
    dates = [(first + timedelta(days=offset)).isoformat() for offset in range(days)]
    builder = _Builder(rng, dates, layout.shows("time"))
    for error in errors or ():
        if error != "eob_mismatch":
            getattr(builder, error)()
    if errors is not None:
        # Valid cases that look like errors.
        if rng.random() < 0.7:
            builder.valid_repeat()
        if rng.random() < 0.4:
            builder.allowed_pair()
    builder.fill()
    builder.lines = _ordered(rng, builder.lines, layout)
    for number, line in enumerate(builder.lines, 1):
        line["id"] = f"bill-{number}"
    return builder


def _totals(lines: list[Line], shares: list[Share]) -> dict[str, int]:
    charges = sum(line["chargeCents"] for line in lines)
    adjustments = charges - sum(allowed for allowed, _, _ in shares)
    paid = sum(plan_paid for _, plan_paid, _ in shares)
    return {
        "chargesCents": charges,
        "adjustmentsCents": adjustments,
        "insurancePaidCents": paid,
        "patientDueCents": charges - adjustments - paid,
    }


def _plant_mismatch(rng: random.Random, totals: dict[str, int]) -> dict[str, Any]:
    """The bill takes off less than the EOB shows, so it asks the patient for more."""
    # The discount varies less between bills, so a cut there can stand out. Use it only when
    # too little insurance is credited.
    credit = "insurancePaidCents" if totals["insurancePaidCents"] >= 1000 else "adjustmentsCents"
    # A tiny bill may hold less than the usual smallest difference.
    extra = rng.randrange(min(1000, totals[credit]), min(totals[credit], 40000) + 1)
    totals[credit] -= extra
    totals["patientDueCents"] += extra
    return {"check": "eob_mismatch", "lineIds": [], "amountCents": extra}


def _answer_key(builder: _Builder) -> dict[str, list[dict[str, Any]]]:
    findings = [
        {"check": check, "lineIds": [line["id"] for line in involved]}
        | ({} if amount is None else {"amountCents": amount})
        for check, involved, amount in builder.findings
    ]
    must_not_flag = [
        {"check": check, "lineIds": [line["id"] for line in involved], "reason": reason}
        for check, involved, reason in builder.must_not_flag
    ]
    return {"findings": findings, "mustNotFlag": must_not_flag}


def _bill_source(
    rng: random.Random, provider: str, lines: list[Line], totals: dict[str, int], last_day: str
) -> dict[str, Any]:
    statement = date.fromisoformat(last_day) + timedelta(days=rng.randrange(10, 45))
    return {
        "provider": provider,
        "accountNumber": f"ACC-{rng.randrange(10**6, 10**7)}",
        "statementDate": statement.isoformat(),
        "lines": lines,
        "totals": totals,
    }


def _eob_source(
    rng: random.Random, plan: str, provider: str, lines: list[Line], shares: list[Share]
) -> dict[str, Any]:
    return {
        "plan": f"{plan} (fictional)",
        "claimNumber": f"CLM-{rng.randrange(10**6, 10**7)}",
        "provider": provider,
        "lines": [
            {
                "id": f"eob-{number}",
                "serviceDate": line["serviceDate"],
                "description": line["description"],
                "billedCents": line["chargeCents"],
                "allowedCents": allowed,
                "planPaidCents": plan_paid,
                "patientOwesCents": share,
            }
            for number, (line, (allowed, plan_paid, share)) in enumerate(
                zip(lines, shares, strict=True), 1
            )
        ],
        "patientOwesCents": sum(share for _, _, share in shares),
    }


def _identity(patient: Patient, layouts: list[Layout]) -> dict[str, list[str]]:
    """Every identity string exactly as printed, so that masking can be tested against it."""
    return {
        "names": sorted({printed_name(patient, layout) for layout in layouts}),
        "addressLines": [patient[key] for key in ("street", "unit", "city") if patient[key]],
        "birthDates": sorted({layout.day(patient["birthDate"]) for layout in layouts}),
        "memberNumbers": [patient["memberNumber"]],
    }


def write_sample(
    directory: Path,
    rng: random.Random,
    bill_layout: Layout,
    eob_layout: Layout,
    errors: tuple[str, ...] | None,
    long: bool,
) -> bool:
    """Write one bill, its answer key and identity, and perhaps an EOB. Returns hasEob."""
    builder = _plan_lines(rng, bill_layout, errors, long)
    lines = builder.lines
    shares = _insure(rng, lines)
    totals = _totals(lines, shares)
    planted = errors or ()
    has_eob = errors is not None and ("eob_mismatch" in planted or rng.random() < EOB_SHARE)
    key = _answer_key(builder)
    if "eob_mismatch" in planted:
        key["findings"].append(_plant_mismatch(rng, totals))

    directory.mkdir(parents=True)
    pool = POOLS[bill_layout.split]
    person = patient(rng, pool)
    provider = f"{rng.choice(pool.providers)} (fictional)"
    printed = [] if errors is None else lines
    source = _bill_source(rng, provider, printed, totals, builder.dates[-1])
    bill = render_bill(source, directory / "bill.pdf", bill_layout, person)
    write_documents(directory, {"bill": bill})
    layouts = [bill_layout]
    if has_eob:
        plan = rng.choice(pool.plans)
        source = _eob_source(rng, plan, provider, lines, shares)
        eob = render_eob(source, directory / "eob.pdf", eob_layout, person)
        write_documents(directory, {"eob": eob})
        layouts.append(eob_layout)

    for name, value in (("identity", _identity(person, layouts)), ("expected", key)):
        (directory / f"{name}.json").write_text(json.dumps(value, indent=2) + "\n")
    return has_eob


def generate(out: Path, split: str, count: int, seed: int) -> None:
    target = out / split
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"{target} is not empty; remove it or choose another --out")
    bill_layouts = [layout for layout in BILL_LAYOUTS if layout.split == split]
    eob_layouts = [layout for layout in EOB_LAYOUTS if layout.split == split]
    target.mkdir(parents=True, exist_ok=True)
    manifest = []
    for index in range(count):
        block, position = divmod(index, len(SCENARIOS))
        # Seeded per bill, so bill N does not depend on the count. Not used for security.
        order = list(SCENARIOS)
        random.Random(f"{seed}:{split}:block:{block}").shuffle(order)  # noqa: S311
        rng = random.Random(f"{seed}:{split}:{index}")  # noqa: S311
        name = f"{split}-{seed}-{index + 1:05d}"
        bill_layout = bill_layouts[index % len(bill_layouts)]
        eob_layout = rng.choice(eob_layouts)
        long = rng.random() < LONG_BILL_SHARE
        has_eob = write_sample(target / name, rng, bill_layout, eob_layout, order[position], long)
        manifest.append(
            {
                "id": name,
                "billLayout": bill_layout.name,
                "eobLayout": eob_layout.name if has_eob else None,
            }
        )
    record = {"split": split, "seed": seed, "samples": manifest}
    (target / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--count", type=int, required=True, help="number of bills")
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", type=Path, default=DATA / "generated")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be at least 1")
    try:
        generate(args.out, args.split, args.count, args.seed)
    except FileExistsError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
