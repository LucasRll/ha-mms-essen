"""Allergen, ingredient and additive codes used in RCS-MMS menu texts.

Menu texts carry codes in open parentheses, e.g. ``Backfischfilet(a1,d mit Soße(a1,g``.
Lists taken from the Bördeküche ordering site (Allergene / Inhaltsstoffe / Zusatzstoffe).
"""

from __future__ import annotations

import re

ALLERGENS: dict[str, str] = {
    "a": "Gluten",
    "a1": "Gluten (Weizen)",
    "a2": "Gluten (Roggen)",
    "a3": "Gluten (Gerste)",
    "a4": "Gluten (Hafer)",
    "aa": "Weizen",
    "ab": "Gluten (Roggen)",
    "ac": "Gluten (Gerste)",
    "ad": "Gluten (Hafer)",
    "af": "Dinkel",
    "ag": "Kamut oder Hybridstämme",
    "b": "Krebstiere",
    "c": "Eier",
    "d": "Fisch",
    "e": "Erdnüsse",
    "f": "Soja",
    "g": "Milch",
    "h": "Schalenfrüchte",
    "h1": "Mandeln",
    "h2": "Haselnüsse",
    "h3": "Walnüsse",
    "h4": "Kaschunüsse",
    "h5": "Pecannüsse",
    "h6": "Paranüsse",
    "h7": "Pistazien",
    "h8": "Macadamianüsse",
    "ha": "Mandeln",
    "hb": "Haselnüsse",
    "hc": "Walnüsse",
    "hd": "Kaschunüsse",
    "he": "Pecannüsse",
    "hf": "Paranüsse",
    "hg": "Pistazien",
    "hh": "Macadamianüsse",
    "i": "Sellerie",
    "j": "Senf",
    "k": "Sesamsamen",
    "l": "Sulfite",
    "m": "Lupinen",
    "n": "Weichtiere",
}

INGREDIENTS: dict[str, str] = {
    "A": "Alkohol",
    "B": "Schweinefleisch",
    "C": "Rindfleisch",
    "X": "Alkohol",
    "Y": "Schweinefleisch",
    "Z": "Rindfleisch",
}

# Numeric codes. Unknown numbers are shown as "Zusatzstoff <n>".
ADDITIVES: dict[str, str] = {
    "1": "mit Geschmacksverstärker",
    "2": "mit Antioxidationsmittel",
    "3": "mit Farbstoff",
    "4": "mit Konservierungsstoff",
    "5": "mit Süßungsmittel",
    "6": "mit Phosphat",
    "7": "mit einer Zuckerart und Süßungsmitteln",
}

KNOWN_LETTER_CODES = sorted({*ALLERGENS, *INGREDIENTS}, key=len, reverse=True)

_CODE = r"(?:" + "|".join(map(re.escape, KNOWN_LETTER_CODES)) + r"|\d{1,2})(?![A-Za-zÄÖÜäöüß\d])"
CODE_GROUP_RE = re.compile(rf"\(\s*({_CODE}(?:\s*,\s*{_CODE})*)\s*,?\s*\)?")


def extract_codes(text: str | None) -> list[str]:
    """All codes in a menu text, in order of first appearance."""
    codes: list[str] = []
    for match in CODE_GROUP_RE.finditer((text or "").replace("[br]", " ")):
        for code in re.split(r"\s*,\s*", match.group(1).strip()):
            if code and code not in codes:
                codes.append(code)
    return codes


def _names(codes: list[str], table: dict[str, str]) -> list[str]:
    names: list[str] = []
    for code in codes:
        name = table.get(code)
        if name and name not in names:
            names.append(name)
    return names


def allergens(codes: list[str]) -> list[str]:
    return _names(codes, ALLERGENS)


def ingredients(codes: list[str]) -> list[str]:
    return _names(codes, INGREDIENTS)


def additives(codes: list[str]) -> list[str]:
    result: list[str] = []
    for code in codes:
        if code.isdigit():
            name = ADDITIVES.get(code, f"Zusatzstoff {code}")
            if name not in result:
                result.append(name)
    return result


def strip_codes(text: str) -> str:
    return CODE_GROUP_RE.sub(" ", text)
