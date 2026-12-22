"""Fictional people, providers and plans. No split shares any of them with another.

Masking is tested on these, so names and addresses come in the forms real ones take.
"""

import random
from datetime import date, timedelta
from typing import NamedTuple


class Pool(NamedTuple):
    given: tuple[str, ...]
    surnames: tuple[str, ...]  # includes hyphenated names and names with apostrophes
    streets: tuple[str, ...]
    towns: tuple[str, ...]
    providers: tuple[str, ...]
    plans: tuple[str, ...]


POOLS = {
    "training": Pool(
        ("Avery", "Blair", "Carmen", "Devon", "Elliot", "Farah", "Mary-Kate", "D'Andre"),
        ("Quillfeather", "Vantablum", "O'Marrowby", "Fenwick-Adair", "Thistlegate", "D'Ashcombe"),
        ("Placeholder Lane", "Sample Court", "Specimen Road", "Mockingbird Test Way"),
        ("Sampleton", "Fauxbridge", "Testerly", "North Example"),
        ("Example Valley Hospital", "Sample Ridge Medical Center"),
        ("Example Health Plan", "Sample Mutual Benefits"),
    ),
    "validation": Pool(
        ("Gideon", "Harper", "Imani", "Jonah", "Keisha", "Lorenzo", "Ana-Lucia", "N'Keal"),
        ("Orrenshaw", "Delacroft", "O'Vellin", "Harrowgate-Nunez", "Pemberquist", "L'Estrange"),
        ("Dummy Creek Drive", "Pretend Avenue", "Invented Hollow", "Stand-In Boulevard"),
        ("Mockford", "Demoville", "Port Fiction", "Trialton"),
        ("Mockford General Hospital", "Trialton Community Hospital"),
        ("Demonstration Care Plan", "Pretend Assurance"),
    ),
    "test": Pool(
        ("Marisol", "Nikhil", "Odette", "Priyanka", "Quentin", "Rosalind", "Jean-Paul", "Ra'Shawn"),
        ("Mirewood", "Ashgrove", "O'Tallis", "Villanueva-Brooks", "Kettleridge", "D'Onofrey"),
        ("Fictional Terrace", "Nowhere Parkway", "Imaginary Loop", "Make-Believe Street"),
        ("Phantom Falls", "Notional City", "West Hypothet", "Figment Springs"),
        ("Figment Springs Medical Center", "Notional Memorial Hospital"),
        ("Hypothetical Benefit Trust", "Imaginary Health Cooperative"),
    ),
}

MIDDLE_INITIALS = "ABCDEGHJKLMNPRSTW"
SUFFIXES = ("Jr.", "Sr.", "III")
MIDDLE_SHARE, SUFFIX_SHARE, APARTMENT_SHARE, ZIP4_SHARE = 0.5, 0.2, 0.35, 0.5

Patient = dict[
    str, str
]  # name, given, surname, suffix, street, unit, city, birthDate, memberNumber


def patient(rng: random.Random, pool: Pool) -> Patient:
    given, surname = rng.choice(pool.given), rng.choice(pool.surnames)
    if rng.random() < MIDDLE_SHARE:
        given += f" {rng.choice(MIDDLE_INITIALS)}."
    suffix = rng.choice(SUFFIXES) if rng.random() < SUFFIX_SHARE else ""
    unit = ""
    if rng.random() < APARTMENT_SHARE:
        unit = f"{rng.choice(('Apt', 'Unit', 'Suite'))} {rng.randrange(2, 40)}{rng.choice('ABCD')}"
    postcode = f"00{rng.randrange(100, 500)}"
    if rng.random() < ZIP4_SHARE:
        postcode += f"-{rng.randrange(1000, 10000)}"
    born = date(1940, 1, 1) + timedelta(days=rng.randrange(23000))
    return {
        "name": " ".join(part for part in (given, surname, suffix) if part),
        "given": given,
        "surname": surname,
        "suffix": suffix,
        "street": f"{rng.randrange(100, 9999)} {rng.choice(pool.streets)}",
        "unit": unit,
        "city": f"{rng.choice(pool.towns)}, ZZ {postcode}",
        "birthDate": born.isoformat(),
        "memberNumber": f"MBR-{rng.randrange(10**8, 10**9)}",
    }
