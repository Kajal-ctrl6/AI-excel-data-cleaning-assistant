"""Tests for modules/cleaning_engine.py: each transformation on a tiny table."""

import numpy as np
import pandas as pd
import pytest

from modules import cleaning_engine as ce
from modules.issue_detector import detect_issues
from modules.schemas import Recommendation


def R(action, column=None, decision="approved", **kw) -> Recommendation:
    return Recommendation(id=kw.pop("id", "R001"), source="rules", column=column, issue="test", action=action,
                          confidence=0.9, decision=decision, **kw)


@pytest.fixture
def df():
    return pd.DataFrame({
        "Name": ["  asha  rao", "RAVI KUMAR", "Meera Iyer", "Meera Iyer"],
        "Dept": ["FINANCE", "Fin.", "HR", "HR"],
        "Salary": ["₹50,000", "45000", "TBD", "TBD"],
        "Joined": ["2023-01-15", "25/04/2023", "05/04/2023", "05/04/2023"],
        "City": ["Pune", "N/A", "", ""],
    })


def test_trim_whitespace(df):
    out = ce.run_step(df, R("trim_whitespace", "Name"))
    assert out.df["Name"].tolist()[0] == "asha rao"
    assert int(out.changed.sum()) == 1


def test_standardize_case_title_handles_apostrophes():
    assert ce.apply_case("o'brien-smith", "title") == "O'Brien-Smith"
    assert ce.apply_case("  RAVI   KUMAR ", "title") == "Ravi Kumar"
    assert ce.apply_case("DON'T STOP", "title") == "Don't Stop"
    assert ce.apply_case(42, "upper") == 42


def test_standardize_categories(df):
    out = ce.run_step(df, R("standardize_categories", "Dept", mapping={"FINANCE": "Finance", "Fin.": "Finance"}))
    assert out.df["Dept"].tolist() == ["Finance", "Finance", "HR", "HR"]
    assert int(out.changed.sum()) == 2


def test_convert_to_numeric_never_guesses(df):
    out = ce.run_step(df, R("convert_to_numeric", "Salary"))
    assert out.df["Salary"].tolist() == [50000, 45000, "TBD", "TBD"]
    assert isinstance(out.df["Salary"][0], int)
    assert "could not be converted" in out.note


def test_standardize_date_uses_evidence_and_skips_nothing_valid(df):
    # 25/04/2023 proves the NN/NN pattern is day-first, so 05/04/2023 is 5 April.
    out = ce.run_step(df, R("standardize_date", "Joined", date_format="DD-MM-YYYY"))
    assert out.df["Joined"].tolist() == ["15-01-2023", "25-04-2023", "05-04-2023", "05-04-2023"]


def test_ambiguous_dates_left_alone_without_user_choice():
    d = pd.DataFrame({"D": ["05/04/2023", "2023-01-02"]})
    out = ce.run_step(d, R("standardize_date", "D", date_format="YYYY-MM-DD"))
    assert out.df["D"].tolist() == ["05/04/2023", "2023-01-02"]
    out = ce.run_step(d, R("standardize_date", "D", date_format="YYYY-MM-DD", date_order="month_first"))
    assert out.df["D"].tolist() == ["2023-05-04", "2023-01-02"]


def test_missing_flag_leave_blank_and_unknown(df):
    flag = ce.run_step(df, R("suggest_missing_value_action", "City", missing_strategy="flag_for_review"))
    assert flag.df["City"].tolist() == df["City"].tolist()  # values untouched
    assert flag.df["Flag: City missing"].tolist() == ["", "Missing", "Missing", "Missing"]
    blank = ce.run_step(df, R("suggest_missing_value_action", "City", missing_strategy="leave_blank"))
    assert blank.df["City"].tolist()[0] == "Pune" and blank.df["City"].iloc[1:].isna().all()
    unknown = ce.run_step(df, R("suggest_missing_value_action", "City", missing_strategy="mark_as_unknown"))
    assert unknown.df["City"].tolist() == ["Pune", "Unknown", "Unknown", "Unknown"]


def test_unknown_never_written_into_numeric_column():
    d = pd.DataFrame({"Amount": ["100", "", "300"]})
    out = ce.run_step(d, R("suggest_missing_value_action", "Amount", missing_strategy="mark_as_unknown"))
    assert out.df["Amount"].tolist() == ["100", "", "300"]
    assert "Flag: Amount missing" in out.df.columns


def test_remove_exact_duplicates_keeps_first_and_labels(df):
    out = ce.run_step(df, R("remove_exact_duplicates"))
    assert out.rows_removed == [3]
    assert list(out.df.index) == [0, 1, 2]  # original row labels kept for traceability


def test_rows_that_only_become_identical_are_not_deleted():
    d = pd.DataFrame({"Name": ["Asha Rao", "ASHA RAO"], "City": ["Pune", "Pune"]})
    recs = [R("standardize_case", "Name", id="R001", case_style="title"), R("remove_exact_duplicates", id="R002")]
    result = ce.apply_plan(d, recs)
    assert len(result.df) == 2  # possible duplicates are never deleted


def test_flags_do_not_change_values(df):
    issues = detect_issues(df)
    for rec in (R("flag_outliers", "Salary"), R("validate_column_values", "Salary", validation_rule="is_number"),
                R("validate_column_values", "Joined", validation_rule="valid_date")):
        out = ce.run_step(df, rec, {i.id: i for i in issues})
        for col in df.columns:
            assert out.df[col].tolist() == df[col].tolist()
        assert out.flag_column in out.df.columns
    out = ce.run_step(df, R("validate_column_values", "Salary", validation_rule="is_number"))
    assert out.flagged == 2


def test_email_rule():
    d = pd.DataFrame({"Email": ["a@example.com", "bad.example.com", None]})
    out = ce.run_step(d, R("validate_column_values", "Email", validation_rule="email"))
    assert out.df["Flag: Email invalid email"].tolist() == ["", "Invalid email", ""]


def test_possible_duplicate_flags_use_detected_groups():
    d = pd.DataFrame({"Name": ["Asha Rao", "ASHA RAO ", "Ravi"], "City": ["Pune", "Pune", "Delhi"]})
    issues = detect_issues(d)
    dup = next(i for i in issues if i.check == "possible_duplicates")
    out = ce.run_step(d, R("flag_possible_duplicate", related_issue_ids=[dup.id]), {i.id: i for i in issues})
    assert out.df["Flag: possible duplicate"].tolist() == ["G1", "G1", ""]


def test_apply_plan_only_runs_approved_and_never_mutates_input(df):
    before = df.copy()
    recs = [
        R("trim_whitespace", "Name", id="R001"),
        R("convert_to_numeric", "Salary", id="R002", decision="rejected"),
        R("standardize_categories", "Dept", id="R003", decision="pending", mapping={"FINANCE": "Finance"}),
        R("standardize_date", "Joined", id="R004", date_format="YYYY-MM-DD", needs_human_input=True),
    ]
    result = ce.apply_plan(df, recs)
    pd.testing.assert_frame_equal(df, before)
    assert result.applied_ids == ["R001"]
    reasons = dict(result.skipped)
    assert reasons["R002"] == "rejected by you" and reasons["R003"] == "not approved"
    assert "day-first" in reasons["R004"]
    assert result.df["Salary"].tolist() == df["Salary"].tolist()


def test_change_log_records_every_cell(df):
    recs = [R("standardize_categories", "Dept", id="R001", mapping={"FINANCE": "Finance", "Fin.": "Finance"}),
            R("remove_exact_duplicates", id="R002")]
    result = ce.apply_plan(df, recs)
    cells = result.changes[result.changes["Column"] == "Dept"]
    assert cells[["Row #", "Original value", "New value"]].values.tolist() == [[2, "FINANCE", "Finance"], [3, "Fin.", "Finance"]]
    assert (result.changes["Column"] == "(entire row)").sum() == 1
    assert result.log["Cells changed"].tolist() == [2, 0] and result.log["Rows removed"].tolist() == [0, 1]


def test_apply_plan_is_repeatable(df):
    recs = [R("trim_whitespace", "Name")]
    a, b = ce.apply_plan(df, recs), ce.apply_plan(df, recs)
    pd.testing.assert_frame_equal(a.df, b.df)


def test_values_differ():
    assert ce._values_differ("50000", 50000)
    assert not ce._values_differ(45000, 45000.0)
    assert ce._values_differ("N/A", None)
    assert not ce._values_differ(None, np.nan)
