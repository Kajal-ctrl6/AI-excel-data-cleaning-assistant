"""Tests for modules/type_inference.py."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from modules import type_inference as ti


@pytest.mark.parametrize("value", [None, np.nan, "", "   ", "N/A", "null", "NaN", "-"])
def test_missing_values(value):
    assert ti.is_missing(value)


@pytest.mark.parametrize("value", ["0", 0, "Pune", "No"])
def test_not_missing(value):
    assert not ti.is_missing(value)


@pytest.mark.parametrize(
    "value, kind",
    [
        (45000, "number"),
        (3.5, "number"),
        ("45000", "number"),
        ("-12.5", "number"),
        ("₹50,000", "formatted_number"),
        ("$1,200.50", "formatted_number"),
        ("Rs. 45000", "formatted_number"),
        ("12,00,000", "formatted_number"),
        ("15%", "formatted_number"),
        ("2023-01-15", "date"),
        ("15/01/2023", "date"),
        ("15-Jan-2023", "date"),
        ("January 15, 2023", "date"),
        (dt.datetime(2023, 1, 15), "date"),
        (pd.Timestamp("2023-01-15"), "date"),
        (True, "boolean"),
        ("yes", "boolean"),
        ("N", "boolean"),
        ("Pune", "text"),
        ("EMP0001", "text"),
        ("asha@example.com", "text"),
    ],
)
def test_classify_value(value, kind):
    assert ti.classify_value(value) == kind


def test_numeric_column():
    info = ti.infer_column_type(pd.Series(["1", "2", "3", "", None], name="qty"))
    assert info.inferred_type == "number"
    assert info.missing_count == 2 and info.non_missing_count == 3


def test_mostly_numeric_with_currency_is_formatted_number():
    s = pd.Series(["45000", "₹50,000", "52000", "$1,000", "60000"] * 4, name="salary")
    assert ti.infer_column_type(s).inferred_type == "formatted_number"


def test_mixed_column():
    s = pd.Series(["2023-01-01", "hello", "42", "yes", "world"], name="junk")
    info = ti.infer_column_type(s)
    assert info.inferred_type == "mixed"
    assert info.confidence < 0.9


def test_empty_column():
    info = ti.infer_column_type(pd.Series(["", None, "N/A"], name="blank"))
    assert info.inferred_type == "empty" and info.missing_count == 3


def test_does_not_modify_input():
    s = pd.Series([" 45000 ", "₹50,000"], name="s")
    before = s.copy()
    ti.infer_column_type(s)
    pd.testing.assert_series_equal(s, before)


def test_types_overview_shape():
    df = pd.DataFrame({"a": ["1", "2"], "b": ["Pune", "Delhi"]})
    out = ti.types_overview(df)
    assert list(out["Column"]) == ["a", "b"]
    assert list(out["Inferred type"]) == ["Number", "Text"]
