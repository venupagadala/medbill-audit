"""The one adapter for code rules and reference prices, so that other data can replace them."""

from datetime import date
from pathlib import Path

from pydantic import BaseModel

DIRECTORY = Path(__file__).parents[4] / "data/codeset"


class Rule(BaseModel):
    code: str
    includes: str
    effectiveFrom: date
    effectiveTo: date | None  # The last day the rule applies.
    modifierAllowed: bool
    reason: str

    def in_force(self, day: date) -> bool:
        return self.effectiveFrom <= day and (self.effectiveTo is None or day <= self.effectiveTo)


class _Price(BaseModel):
    code: str
    referencePriceCents: int | None


class _Codes(BaseModel):
    version: str
    codes: list[_Price]


class _Conflicts(BaseModel):
    version: str
    conflicts: list[Rule]


class Codeset(BaseModel):
    version: str
    prices: dict[str, int]  # Per unit. A code without a reference price is left out.
    rules: list[Rule]


def load(directory: Path = DIRECTORY) -> Codeset:
    codes = _Codes.model_validate_json((directory / "codes.json").read_bytes())
    conflicts = _Conflicts.model_validate_json((directory / "conflicts.json").read_bytes())
    if codes.version != conflicts.version:
        raise ValueError("The prices and the rules have different versions")
    prices = {
        entry.code: entry.referencePriceCents
        for entry in codes.codes
        if entry.referencePriceCents is not None
    }
    return Codeset(version=codes.version, prices=prices, rules=conflicts.conflicts)
