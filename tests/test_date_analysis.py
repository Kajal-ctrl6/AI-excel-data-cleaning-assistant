"""Tests for modules/date_analysis.py."""

import datetime as dt

import pandas as pd

from modules.date_analysis import analyse_dates


def _status(series):
    a = analyse_dates(pd.Series(series, name="d"))
    return {series[i]: v.status for i, v in a.values.items()}, a


def test_iso_and_text_month_dates_are_valid():
    status, a = _status(["2023-01-15", "15-Jan-2023", "January 15, 2023"])
    assert set(status.values()) == {"valid"}
    assert {v.value for v in a.values.values()} == {dt.date(2023, 1, 15)}


def test_day_first_evidence_resolves_ambiguity():
    # 25/04/2023 can only be day-first, so 05/04/2023 in the same pattern is 5 April.
    status, a = _status(["25/04/2023", "05/04/2023"])
    assert a.order_by_pattern["NN/NN/YYYY"] == "day_first"
    assert status["05/04/2023"] == "valid"
    assert a.values[1].value == dt.date(2023, 4, 5)


def test_month_first_evidence():
    status, a = _status(["04-25-2023", "05-04-2023"])
    assert a.order_by_pattern["NN-NN-YYYY"] == "month_first"
    assert a.values[1].value == dt.date(2023, 5, 4)


def test_no_evidence_means_ambiguous_never_guessed():
    status, a = _status(["05/04/2023", "06/07/2023"])
    assert set(status.values()) == {"ambiguous"}
    assert all(v.value is None for v in a.values.values())


def test_same_day_and_month_is_not_ambiguous():
    status, _ = _status(["05/05/2023"])
    assert status["05/05/2023"] == "valid"


def test_conflicting_order():
    _, a = _status(["25/04/2023", "04/25/2023"])
    assert a.order_by_pattern["NN/NN/YYYY"] == "conflict"


def test_invalid_dates():
    status, _ = _status(["31/02/2021", "2023-13-05", "00/00/0000", "not available"])
    assert set(status.values()) == {"invalid"}


def test_out_of_range_year():
    status, _ = _status(["1850-01-01", "2023-01-01"])
    assert status["1850-01-01"] == "out_of_range"


def test_native_excel_dates_and_missing():
    s = pd.Series([pd.Timestamp("2023-01-15"), None, ""], name="d")
    a = analyse_dates(s)
    assert list(a.values) == [0]  # missing cells are skipped
    assert a.values[0].pattern == "Excel date" and a.values[0].status == "valid"
