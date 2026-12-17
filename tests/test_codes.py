"""Allergen / ingredient / additive codes."""

from __future__ import annotations

import json
import re
from pathlib import Path

from custom_components.mms_essen.api import clean_menu_text
from custom_components.mms_essen.codes import (
    ADDITIVES,
    ALLERGENS,
    INGREDIENTS,
    additives,
    allergens,
    extract_codes,
    ingredients,
)

TEXTS = {
    v["menueText"]
    for v in json.loads((Path(__file__).parent / "fixtures" / "har_replay.json").read_text())[
        "speiseplan_range"
    ]["response"]["content"]["menuetexte"].values()
}


def test_backfisch() -> None:
    text = (
        "Backfischfilet(a1,d (Alaska-Seelachs im Backteig)[br]mit Zitronen-Butter-Soße(a1,g "
        "[br]und selbstgemachtem Kartoffelpüree(g, [br]dazu Nachtisch(3,g,h2 "
    )
    codes = extract_codes(text)
    assert codes == ["a1", "d", "g", "3", "h2"]
    assert allergens(codes) == ["Gluten (Weizen)", "Fisch", "Milch", "Haselnüsse"]
    assert additives(codes) == ["mit Farbstoff"]
    assert ingredients(codes) == []


def test_ingredients_and_two_letter_codes() -> None:
    codes = extract_codes("Schnitzel(Y,af,hb) mit Soße (zu Reis)(B")
    assert codes == ["Y", "af", "hb", "B"]
    assert ingredients(codes) == ["Schweinefleisch"]
    assert allergens(codes) == ["Dinkel", "Haselnüsse"]
    assert clean_menu_text("Schnitzel(Y,af,hb) mit Soße (zu Reis)") == "Schnitzel mit Soße (zu Reis)"


def test_unknown_additive() -> None:
    assert additives(["99"]) == ["Zusatzstoff 99"]


def test_all_captured_texts_fully_decoded() -> None:
    for text in TEXTS:
        for code in extract_codes(text):
            assert code in ALLERGENS or code in INGREDIENTS or code in ADDITIVES, (code, text)
        cleaned = clean_menu_text(text)
        # no code group survives cleaning
        assert not re.search(r"\((?:[a-z]\d?|\d)(?:,|\s|$)", cleaned), cleaned


def test_regular_parentheses_kept() -> None:
    text = "Bunte Reispfanne mit Gemüse[br](Karotten, Mais, Blumenkohl,[br]Broccoli) und Rahmsoße(a1,g"
    assert (
        clean_menu_text(text)
        == "Bunte Reispfanne mit Gemüse (Karotten, Mais, Blumenkohl, Broccoli) und Rahmsoße"
    )
    assert extract_codes(text) == ["a1", "g"]
