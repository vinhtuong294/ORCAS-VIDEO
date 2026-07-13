"""Smoke tests for US trend keyword taxonomy.

Run directly:
    python tests/test_trend_taxonomy.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.ai.trend_taxonomy import analyze_us_trend_keywords


def _labels(name):
    return {item["keyword"] for item in analyze_us_trend_keywords(name)["matches"]}


def _matches(name):
    return analyze_us_trend_keywords(name)["matches"]


def test_halloween_typo_is_detected():
    matches = _matches("Holloween Witch Spooky Cute Shirt")
    labels = {item["keyword"] for item in matches}
    assert "Halloween" in labels
    assert any(item["match_type"] in {"typo", "typo_fuzzy"} for item in matches)
    assert matches[0]["keyword"] == "Halloween"


def test_fourth_of_july_typo_is_detected():
    matches = _matches("Forth of July Red White Blue USA Shirt")
    labels = {item["keyword"] for item in matches}
    assert "Independence Day / Fourth of July" in labels
    assert "Patriotic USA" in labels


def test_fishing_and_fathers_day_niches_are_detected():
    labels = _labels("Bass Fishing Dad Father's Day Gift Shirt")
    assert "Fishing / Angler" in labels
    assert "Father's Day" in labels


def test_book_lover_keywords_are_detected():
    labels = _labels("Booktok Book Lover Just One More Chapter Sweatshirt")
    assert "Book Lover / BookTok" in labels


def test_country_concert_and_western_keywords_are_detected():
    labels = _labels("Fellas Club Western T-shirt Country Concert Apparel Country Music Shirt")
    assert "Country Concert / Country Music" in labels
    assert "Western / Rodeo / Cowboy" in labels


def test_semantic_reader_girlie_maps_to_book_lover():
    matches = _matches("Bookish Girl Cozy Sweatshirt")
    labels = {item["keyword"] for item in matches}
    assert "Book Lover / BookTok" in labels
    assert any(item["match_type"] == "semantic" for item in matches)


def test_scores_and_freshness_are_present():
    match = _matches("Faith Over Fear Christian Shirt")[0]
    assert "overall_score" in match
    assert "freshness_score" in match
    assert match["confidence_label"] in {"high", "medium", "low"}


def test_supplemental_hashtag_rescues_generic_product_name():
    data = analyze_us_trend_keywords(
        "Unisex Heavy Cotton Tee 123",
        supplemental_terms=["mothersdaygift", "dogmom"],
    )
    labels = {item["keyword"] for item in data["matches"]}
    assert "Mother's Day" in labels
    assert data["has_supplemental_matches"] is True
    assert any(item["source"] == "video_hashtag" for item in data["matches"])


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
            passed += 1
        except Exception as exc:
            print(f"FAIL  {fn.__name__}: {exc}")
    print(f"\n{passed}/{len(fns)} passed")
