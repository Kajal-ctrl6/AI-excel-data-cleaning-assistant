"""Tests for modules/category_matching.py."""

from modules.category_matching import find_category_groups, loose_key


def _groups(vc):
    return {g.canonical: g for g in find_category_groups(vc)}


def test_case_and_spacing_variants():
    g = _groups({"Finance": 10, "FINANCE": 2, " finance ": 1})["Finance"]
    assert g.mapping == {"FINANCE": "Finance", " finance ": "Finance"}
    assert g.method == "case_spacing" and g.confidence == 0.95
    assert g.affected_rows == 3


def test_punctuation_and_accents():
    assert loose_key("H.R.") == "hr" and loose_key("Puné") == "pune"
    g = _groups({"Pune": 9, "Puné": 1})["Pune"]
    assert g.mapping == {"Puné": "Pune"} and g.method == "punctuation"


def test_fuzzy_spelling():
    g = _groups({"Hyderabad": 20, "Hyderbad": 2})["Hyderabad"]
    assert g.method == "fuzzy"


def test_prefix_abbreviation_has_low_confidence():
    g = _groups({"Finance": 10, "Fin": 2, "FINANCE": 1})["Finance"]
    assert g.confidence_of("FINANCE") == 0.95
    assert g.confidence_of("Fin") == 0.60


def test_codes_differing_by_digits_are_not_merged():
    assert find_category_groups({"Customer 001": 3, "Customer 002": 4, "Customer 003": 1}) == []


def test_distinct_categories_untouched():
    assert find_category_groups({"North": 5, "South": 5, "East": 5, "West": 5}) == []


def test_canonical_prefers_tidy_value_when_counts_close():
    g = find_category_groups({"hr": 5, "HR": 4})[0]
    assert g.canonical == "HR"


def test_canonical_is_most_frequent_when_clear():
    g = find_category_groups({"Sales": 20, "SALES": 2, "sales": 1})[0]
    assert g.canonical == "Sales" and g.support == round(20 / 23, 3)
