"""Tests for modules/quality_score.py, with hand-calculated expectations."""

import pandas as pd
import pytest

from config import settings
from modules import quality_score as qs
from modules.issue_detector import detect_issues


def score(df, keys=None):
    return qs.compute_quality(df, detect_issues(df, key_columns=keys or []), keys)


def test_perfect_data_scores_100():
    df = pd.DataFrame({"City": ["Pune", "Delhi", "Mumbai"], "Amount": ["10", "20", "30"]})
    s = score(df)
    assert s.overall == 100.0
    assert all(v == 100.0 for v in s.dimensions.values() if v is not None)


def test_completeness_counts_missing_cells():
    df = pd.DataFrame({"A": ["x", "", "N/A", "y"], "B": ["1", "2", "3", "4"]})
    assert score(df).dimensions["Completeness"] == pytest.approx(75.0)  # 2 of 8 cells missing


def test_uniqueness_rows_and_keys():
    df = pd.DataFrame({"ID": ["E1", "E1", "E2", "E3"], "Name": ["a", "a", "b", "c"]})
    s = score(df, keys=["ID"])
    # 1 duplicate row of 4 -> 75; 1 repeated key of 4 -> 75
    assert s.dimensions["Uniqueness"] == pytest.approx(75.0)


def test_consistency_and_validity():
    df = pd.DataFrame({"City": ["Pune ", "Pune", "Delhi", "Delhi"],
                       "Email": ["a@x.com", "bad", "c@x.com", "d@x.com"]})
    s = score(df)
    assert s.dimensions["Consistency"] == pytest.approx(87.5)  # 1 padded value of 8 non-missing cells
    assert s.dimensions["Validity"] == pytest.approx(87.5)  # 1 invalid email of 8


def test_accuracy_only_where_a_rule_exists():
    text_only = pd.DataFrame({"City": ["Pune", "Delhi"]})
    s = score(text_only)
    assert s.dimensions["Accuracy"] is None
    assert "Accuracy" not in s.weights and sum(s.weights.values()) == pytest.approx(1.0)


def test_weights_are_configurable(monkeypatch):
    df = pd.DataFrame({"A": ["x", "", "y", "z"]})
    monkeypatch.setattr(settings, "QUALITY_WEIGHTS", {"Completeness": 1.0, "Uniqueness": 0, "Validity": 0,
                                                      "Consistency": 0, "Accuracy": 0})
    assert score(df).overall == pytest.approx(75.0)


def test_comparison_table_and_flag_columns_ignored():
    df = pd.DataFrame({"A": ["x ", "y"], "Flag: A missing": ["", "Missing"]})
    s = score(df)
    assert list(s.per_column["Column"]) == ["A"]
    table = qs.comparison_table(s, s)
    assert table.loc[0, "Dimension"] == "Overall" and table["Change"].fillna(0).eq(0).all()
    assert "After" not in qs.comparison_table(s, None).columns
