"""Tests for modules/value_parsing.py."""

import numpy as np
import pytest

from modules.value_parsing import to_number


@pytest.mark.parametrize(
    "value, expected",
    [
        (45000, 45000.0),
        (12.5, 12.5),
        ("45000", 45000.0),
        (" -12.5 ", -12.5),
        ("₹50,000", 50000.0),
        ("$1,200.50", 1200.5),
        ("Rs. 45000", 45000.0),
        ("INR 45000", 45000.0),
        ("12,00,000", 1200000.0),
        ("(300)", -300.0),
        ("15%", 15.0),
        ("1e3", 1000.0),
    ],
)
def test_parses_clear_numbers(value, expected):
    assert to_number(value) == pytest.approx(expected)


@pytest.mark.parametrize("value", [None, np.nan, "", "N/A", "TBD", "ten", "2.5 lakh", "1,2,3", "12-05-2023", True, "abc123"])
def test_refuses_to_guess(value):
    assert to_number(value) is None


@pytest.mark.parametrize("text", ["3,50 €", "1,5", "12,3456", "1.234,56"])
def test_ambiguous_decimal_commas_are_not_guessed(text):
    assert to_number(text) is None


@pytest.mark.parametrize("text, expected", [("1,234,567", 1234567.0), ("12,34,567", 1234567.0), ("1,000.5", 1000.5)])
def test_real_thousands_groups_still_parse(text, expected):
    assert to_number(text) == expected
