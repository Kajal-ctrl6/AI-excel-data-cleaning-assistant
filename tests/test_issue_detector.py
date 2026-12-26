"""Tests for modules/issue_detector.py: each rule on a small, hand-made table."""

import pandas as pd
import pytest

from modules import issue_detector as idt


def _checks(df, **kw):
    return {(i.check, i.column): i for i in idt.detect_issues(df, **kw)}


def test_missing_values_with_placeholders():
    df = pd.DataFrame({"a": ["x", "", "N/A", "y", None], "b": list("vwxyz")})
    issue = _checks(df)[("missing_values", "a")]
    assert issue.affected_count == 3
    assert issue.details["placeholders"] == {"N/A": 1}
    assert issue.suggested_action == "suggest_missing_value_action"
    assert ("missing_values", "b") not in _checks(df)


def test_exact_duplicates_and_key_duplicates():
    df = pd.DataFrame({
        "Emp_ID": ["E1", "E2", "E2", "E3", "E1"],
        "Name": ["Asha", "Ravi", "RAVI ", "Meera", "Asha"],
    })
    checks = _checks(df, key_columns=["Emp_ID"])
    assert checks[("exact_duplicate_rows", None)].affected_count == 1
    assert checks[("exact_duplicate_rows", None)].rows == [4]
    key = checks[("duplicate_key_values", "Emp_ID")]
    assert key.details["duplicate_values"] == ["E2"]  # E1's repeat is an exact copy, already reported
    poss = checks[("possible_duplicates", None)]
    assert poss.details["groups"] == [[1, 2]]
    assert poss.suggested_action == "flag_possible_duplicate"


def test_key_columns_can_be_overridden():
    df = pd.DataFrame({"code": ["A", "A", "B"], "v": [1, 2, 3]})
    assert ("duplicate_key_values", "code") not in _checks(df, key_columns=[])
    assert ("duplicate_key_values", "code") in _checks(df, key_columns=["code"])


def test_whitespace_issues_are_safe():
    df = pd.DataFrame({"city": ["Pune ", "Pune", "Mumbai  City", "Delhi"]})
    checks = _checks(df)
    assert checks[("leading_trailing_spaces", "city")].requires_review is False
    assert checks[("repeated_spaces", "city")].affected_count == 1


def test_date_issues():
    df = pd.DataFrame({"Joining_Date": ["2023-01-15", "05/04/2023", "2023-02-30", "15-Jan-2023", ""]})
    checks = _checks(df)
    assert ("mixed_date_formats", "Joining_Date") in checks
    assert checks[("invalid_dates", "Joining_Date")].affected_count == 1
    # Nothing in the NN/NN/YYYY values shows day-first or month-first, so 05/04/2023 stays ambiguous.
    amb = checks[("ambiguous_dates", "Joining_Date")]
    assert amb.affected_count == 1 and amb.requires_review


def test_numeric_issues():
    salaries = ["50000", "₹52,000", "48000", "TBD", "-51000"] + [str(50000 + i * 100) for i in range(15)] + ["5000000"]
    df = pd.DataFrame({"Salary": salaries})
    checks = _checks(df)
    assert checks[("formatted_numbers", "Salary")].affected_count == 1
    assert checks[("invalid_numbers", "Salary")].examples == ["TBD"]
    assert checks[("unexpected_negatives", "Salary")].affected_count == 1
    out = checks[("outliers", "Salary")]
    assert "5000000" in out.examples and out.suggested_action == "flag_outliers"


def test_numbers_stored_as_text_in_excel_style_column():
    df = pd.DataFrame({"Qty": [1, 2, "3", 4, 5]}, dtype=object)
    assert _checks(df)[("numbers_stored_as_text", "Qty")].examples == ["3"]


def test_signed_columns_do_not_flag_negatives():
    df = pd.DataFrame({"Net_Change": [10, 12, -3] + list(range(20, 40))})
    assert ("unexpected_negatives", "Net_Change") not in _checks(df)


def test_boolean_styles_map_to_one_pair():
    df = pd.DataFrame({"Paid": ["Yes", "yes", "Y", "No", "N", "TRUE", "Yes", "No"]})
    issue = _checks(df)[("inconsistent_booleans", "Paid")]
    assert issue.details["mapping"] == {"N": "No", "TRUE": "Yes", "Y": "Yes", "yes": "Yes"}


def test_invalid_emails():
    df = pd.DataFrame({"Email": ["a@example.com", "bexample.com", "c@@example.com", "d@example", "e@x.org"]})
    issue = _checks(df)[("invalid_emails", "Email")]
    assert issue.affected_count == 3


def test_category_variants():
    df = pd.DataFrame({"Dept": ["Finance"] * 6 + ["FINANCE", "Fin", "HR", "HR", "hr", "Sales", "Sales"]})
    issue = _checks(df)[("category_variants", "Dept")]
    assert issue.details["mapping"] == {"FINANCE": "Finance", "Fin": "Finance", "hr": "HR"}
    assert issue.details["confidence"]["Fin"] < issue.details["confidence"]["FINANCE"]
    assert issue.suggested_action == "standardize_categories"


def test_every_suggested_action_is_predefined_and_input_untouched():
    df = pd.DataFrame({"a": [" x", "X", None, "1"], "b": ["2023-01-01", "bad", "", "01/02/2023"]})
    before = df.copy()
    for issue in idt.detect_issues(df):
        assert issue.suggested_action in idt.ACTION_TYPES
    pd.testing.assert_frame_equal(df, before)


def test_ids_are_sequential_and_sorted_by_severity():
    df = pd.DataFrame({"Emp_ID": ["E1", "E1", "E2"], "City": ["Pune ", "Pune", "Delhi"]})
    issues = idt.detect_issues(df)
    assert [i.id for i in issues] == [f"I{n:03d}" for n in range(1, len(issues) + 1)]
    order = [idt.SEVERITY_ORDER[i.severity] for i in issues]
    assert order == sorted(order)


def test_sample_dataset_finds_planted_problems():
    from config import settings
    from modules import file_handler as fh

    path = settings.SAMPLE_DIR / "employees_messy.xlsx"
    if not path.exists():
        pytest.skip("Run scripts/generate_sample_data.py first")
    df = fh.read_table(path.name, path.read_bytes(), "Employees").df
    found = {(i.check, i.column) for i in idt.detect_issues(df)}
    for expected in [
        ("exact_duplicate_rows", None), ("possible_duplicates", None), ("duplicate_key_values", "Employee_ID"),
        ("category_variants", "Department"), ("category_variants", "Location"), ("mixed_date_formats", "Joining_Date"),
        ("invalid_dates", "Joining_Date"), ("formatted_numbers", "Annual_Salary"), ("invalid_numbers", "Annual_Salary"),
        ("unexpected_negatives", "Annual_Salary"), ("outliers", "Annual_Salary"), ("invalid_emails", "Email"),
        ("leading_trailing_spaces", "Employee_Name"), ("missing_values", "Employment_Status"),
        ("missing_values", "Employee_ID"),
    ]:
        assert expected in found, expected


def test_numeric_rows_are_not_fuzzy_duplicates():
    import numpy as np
    df = pd.DataFrame({"x": [str(v) for v in np.arange(60) * 1.5], "y": [str(v) for v in range(60)]})
    assert not [i for i in idt.detect_issues(df) if i.check == "possible_duplicates"]


def test_fuzzy_duplicates_need_matching_numbers():
    df = pd.DataFrame({"Name": ["Priya Sharma", "Priya Sharmaa", "Rahul Verma", "Rahul Vermaa"] + [f"Person {i}" for i in range(10)],
                       "Qty": ["5", "5", "3", "7"] + [str(i) for i in range(10)]})
    groups = [i for i in idt.detect_issues(df) if i.check == "possible_duplicates"][0].details["groups"]
    assert groups == [[0, 1]]
