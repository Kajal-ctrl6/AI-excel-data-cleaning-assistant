"""Tests for modules/data_profiler.py. Expected values are worked out by hand."""

import numpy as np
import pandas as pd
import pytest

from modules import data_profiler as dp


@pytest.fixture
def df() -> pd.DataFrame:
    return pd.DataFrame({
        "ID": ["E1", "E2", "E3", "E3", None, "E5"],
        "Dept": ["Finance", "FINANCE", " Finance", "HR", "hr", "HR"],
        "Salary": ["₹50,000", "45000", "TBD", "", 60000, "-1,000"],
        "Notes": [None, "", "N/A", None, np.nan, "null"],
    })


def test_dataset_totals(df):
    p = dp.profile_dataset(df)
    assert (p.row_count, p.column_count, p.total_cells) == (6, 4, 24)
    # ID: 1, Dept: 0, Salary: 1 (""; "TBD" is present but non-numeric), Notes: 6
    assert p.missing_cells == 8
    assert p.empty_columns == ["Notes"]
    assert p.missing_pct == pytest.approx(8 / 24 * 100)


def test_missing_and_unique_counts(df):
    c = dp.profile_dataset(df).column("ID")
    assert c.missing_count == 1 and c.non_null_count == 5
    assert c.missing_pct == pytest.approx(16.67)
    assert c.unique_count == 4 and c.duplicate_count == 1
    assert not c.is_unique


def test_numeric_stats_use_only_clean_values(df):
    c = dp.profile_dataset(df).column("Salary")
    # 4 of 5 values are numeric (80%), below the 90% bar, so the column is "mixed",
    # but it is mostly numeric so statistics are still computed.
    assert c.inferred_type == "mixed"
    # parsed: 50000, 45000, 60000, -1000 ; "TBD" could not be converted
    assert c.numeric_parsed == 4 and c.numeric_unparsed == 1
    assert c.min == -1000 and c.max == 60000
    assert c.mean == pytest.approx(38500)
    assert c.median == pytest.approx(47500)
    assert c.negative_count == 1


def test_formatting_hints(df):
    c = dp.profile_dataset(df).column("Dept")
    assert c.leading_trailing_space == 1  # " Finance"
    assert c.case_variant_groups == 2  # {Finance, FINANCE, " Finance"}, {HR, hr}
    assert sorted(map(sorted, c.case_variant_examples)) == [[" Finance", "FINANCE", "Finance"], ["HR", "hr"]]
    assert c.top_values[0] == ("HR", 2)


def test_text_column_has_no_numeric_stats(df):
    c = dp.profile_dataset(df).column("Dept")
    assert c.min is None and c.mean is None and c.numeric_parsed is None


def test_exact_duplicate_rows():
    df = pd.DataFrame({"a": [1, 1, 2, 1], "b": ["x", "x", "y", "x"]})
    assert dp.count_exact_duplicate_rows(df) == 2  # the 2nd and 4th rows repeat the 1st


def test_duplicate_rows_with_mixed_types():
    df = pd.DataFrame({"a": [1, "1", 2], "b": [None, None, "z"]}, dtype=object)
    assert dp.count_exact_duplicate_rows(df) == 1


def test_multiple_inner_spaces():
    c = dp.profile_column(pd.Series(["Asha  Rao", "Asha Rao", "Ravi"], name="n"))
    assert c.multiple_spaces == 1
    assert c.case_variant_groups == 1


def test_profiler_does_not_modify_input(df):
    before = df.copy()
    dp.profile_dataset(df)
    pd.testing.assert_frame_equal(df, before)


def test_summary_table_columns(df):
    out = dp.summary_table(dp.profile_dataset(df))
    assert list(out["Column"]) == ["ID", "Dept", "Salary", "Notes"]
    assert {"Missing %", "Unique", "Min", "Max", "Most frequent"} <= set(out.columns)


def test_sample_dataset_profile():
    from config import settings
    from modules import file_handler as fh

    path = settings.SAMPLE_DIR / "employees_messy.xlsx"
    if not path.exists():
        pytest.skip("Run scripts/generate_sample_data.py first")
    df = fh.read_table(path.name, path.read_bytes(), "Employees").df
    p = dp.profile_dataset(df)
    assert p.exact_duplicate_rows == 6  # planted by the generator
    assert p.column("Department").case_variant_groups >= 3
    assert p.column("Annual_Salary").negative_count > 0
