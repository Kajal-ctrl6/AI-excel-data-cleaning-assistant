"""Tests for modules/validation_engine.py."""

import pandas as pd

from modules import cleaning_engine as ce
from modules import validation_engine as ve
from modules.issue_detector import detect_issues
from modules.schemas import Recommendation


def R(action, column=None, rid="R001", decision="approved", **kw):
    return Recommendation(id=rid, source="rules", column=column, issue="t", action=action, confidence=0.9,
                          decision=decision, **kw)


def _run(df, recs, issues=None):
    issues = issues if issues is not None else detect_issues(df)
    result = ce.apply_plan(df, recs, issues)
    return result, ve.validate_cleaning(df, result, recs, issues)


def _by_name(report):
    return {c.name: c for c in report.checks}


def test_successful_cleaning_passes():
    df = pd.DataFrame({"City": ["Pune ", "Pune", "Delhi", "Delhi"], "Amt": ["₹1,000", "2000", "3000", "4000"]})
    issues = detect_issues(df)
    ws = next(i.id for i in issues if i.check == "leading_trailing_spaces")
    recs = [R("trim_whitespace", "City", "R001", related_issue_ids=[ws]), R("convert_to_numeric", "Amt", "R002")]
    result, report = _run(df, recs, issues)
    assert report.passed
    checks = _by_name(report)
    assert checks["Row count"].status == "pass"
    assert "Amt" in checks["Data types"].detail
    status = report.issue_status.set_index("ID")["Status"]
    assert status[ws] == "Resolved"


def test_remaining_issue_explains_rejection():
    df = pd.DataFrame({"City": ["Pune ", "Pune", "Delhi"]})
    issues = detect_issues(df)
    ws = issues[0]
    recs = [R("trim_whitespace", "City", decision="rejected", related_issue_ids=[ws.id])]
    _, report = _run(df, recs, issues)
    row = report.issue_status.set_index("ID").loc[ws.id]
    assert row["Status"] == "Remaining" and "rejected" in row["Why"]


def test_unknown_values_are_partly_resolved_not_failed():
    df = pd.DataFrame({"D": ["2023-01-02", "15/01/2023", "31/02/2023", "Jan 5, 2023"]})
    issues = detect_issues(df)
    recs = [R("standardize_date", "D", date_format="YYYY-MM-DD", related_issue_ids=[i.id for i in issues])]
    _, report = _run(df, recs, issues)
    step = next(c for c in report.checks if c.name.startswith("R001"))
    assert step.status == "warn" and "left unchanged" in step.detail
    assert report.passed


def test_detects_unexpected_blanks_and_row_loss():
    df = pd.DataFrame({"A": ["x", "y", "z"]})
    tampered = ce.CleaningResult(df=pd.DataFrame({"A": ["x", None]}, index=[0, 1]),
                                 log=pd.DataFrame(columns=["Rows removed"]), changes=pd.DataFrame(), skipped=[],
                                 applied_ids=[])
    report = ve.validate_cleaning(df, tampered, [], [])
    checks = _by_name(report)
    assert checks["Row count"].status == "fail"
    assert checks["No new blanks in 'A'"].status == "fail"
    assert not report.passed


def test_flag_columns_are_allowed_extra_columns():
    df = pd.DataFrame({"Amt": [str(10 + i) for i in range(12)] + ["99999"]})
    _, report = _run(df, [R("flag_outliers", "Amt")])
    assert _by_name(report)["Columns"].status == "pass"
    assert "flag column" in _by_name(report)["Columns"].detail
