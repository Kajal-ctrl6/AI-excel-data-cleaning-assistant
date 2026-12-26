"""Tests for modules/report_generator.py: workbook structure, safety and content."""

import io
from datetime import datetime

import openpyxl
import pandas as pd
import pytest

from modules import cleaning_engine as ce
from modules import quality_score as qs
from modules import report_generator as rg
from modules import validation_engine as ve
from modules.issue_detector import detect_issues
from modules.schemas import Recommendation


def R(action, column=None, rid="R001", decision="approved", **kw):
    return Recommendation(id=rid, source="rules", column=column, issue="t", action=action, confidence=0.9,
                          decision=decision, **kw)


@pytest.fixture
def bundle():
    df = pd.DataFrame({
        "Name": ["Asha ", "Ravi", "Ravi", "=HYPERLINK(\"http://x\")"],
        "Joined": ["2023-01-15", "15/01/2023", "15/01/2023", "2022-02-01"],
        "Amount": ["₹1,000", "2000", "2000", "-3"],
    })
    issues = detect_issues(df)
    recs = [R("trim_whitespace", "Name", "R001"),
            R("standardize_date", "Joined", "R002", date_format="DD-MM-YYYY"),
            R("convert_to_numeric", "Amount", "R003", decision="rejected"),
            R("remove_exact_duplicates", None, "R004")]
    result = ce.apply_plan(df, recs, issues)
    report = ve.validate_cleaning(df, result, recs, issues)
    before = qs.compute_quality(df, issues)
    after = qs.compute_quality(result.df.reset_index(drop=True), report.issues_after)
    meta = {"file_name": "t.csv", "sheet_name": None, "generated": "now", "rows": "4 → 3"}
    return df, recs, result, report, before, after, meta


def test_workbook_has_all_sheets_and_traceable_log(bundle):
    df, recs, result, report, before, after, meta = bundle
    wb = openpyxl.load_workbook(io.BytesIO(rg.build_workbook(df, result.df, recs, result, report, before, after, meta)))
    assert wb.sheetnames == ["Cleaned_Data", "Original_Data", "Cleaning_Log", "Change_Details",
                             "Data_Quality_Report", "Remaining_Issues"]
    assert wb["Cleaned_Data"].max_row == 4 and wb["Original_Data"].max_row == 5  # header + rows
    log = pd.DataFrame(wb["Cleaning_Log"].values)
    statuses = dict(zip(log[0][1:], log[7][1:]))
    assert statuses == {"R001": "Approved and applied", "R002": "Approved and applied",
                        "R003": "Rejected", "R004": "Approved and applied"}
    assert wb["Original_Data"]["A2"].value == "Asha "  # original preserved exactly


def test_dates_become_real_excel_dates(bundle):
    df, recs, result, report, before, after, meta = bundle
    wb = openpyxl.load_workbook(io.BytesIO(rg.build_workbook(df, result.df, recs, result, report, before, after, meta)))
    cell = wb["Cleaned_Data"]["B2"]
    assert cell.value == datetime(2023, 1, 15) and cell.number_format == "dd-mm-yyyy"


def test_uploaded_text_never_becomes_a_formula(bundle):
    df, recs, result, report, before, after, meta = bundle
    wb = openpyxl.load_workbook(io.BytesIO(rg.build_workbook(df, result.df, recs, result, report, before, after, meta)))
    cell = wb["Original_Data"]["A5"]
    assert cell.data_type == "s" and cell.value.startswith("=HYPERLINK")


def test_csv_escapes_formulas_but_not_negative_numbers():
    assert rg.csv_safe("=SUM(A1)") == "'=SUM(A1)"
    assert rg.csv_safe("@cmd") == "'@cmd"
    assert rg.csv_safe("-3") == "-3" and rg.csv_safe("-1.5") == "-1.5"
    assert rg.csv_safe("-x") == "'-x"
    text = rg.to_csv_bytes(pd.DataFrame({"a": ["₹1", "=1+1"]})).decode("utf-8-sig")
    assert "₹1" in text and "'=1+1" in text


def test_html_report_and_quality_summary(bundle):
    df, recs, result, report, before, after, meta = bundle
    html = rg.html_report(meta, before, after, recs, result, report).decode()
    assert "Data Cleaning Report" in html and "Quality scores" in html and "not proof" in html
    assert "<script" not in html.lower()
    summary = rg.quality_summary_csv(before, after).decode("utf-8-sig")
    assert summary.startswith("Dimension") and "Completeness" in summary


def test_export_without_cleaning(bundle):
    df, recs, _, _, before, _, meta = bundle
    data = rg.build_workbook(df, df, [], None, None, before, None, meta)
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb["Remaining_Issues"]["A2"].value == "No remaining issues."
    assert rg.html_report(meta, before, None, [], None, None)
