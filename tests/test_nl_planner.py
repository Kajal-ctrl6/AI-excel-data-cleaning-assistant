"""Tests for modules/nl_planner.py (offline planner) and the AI planner with a fake client."""

import pandas as pd
import pytest

from modules import nl_planner as nl
from modules.issue_detector import detect_issues
from modules.recommendation_validator import validate_analysis
from modules.schemas import NLPlan

COLUMNS = ["Employee_ID", "Employee_Name", "Department", "Joining_Date", "Annual_Salary", "Location", "Email",
           "Employment_Status"]


@pytest.mark.parametrize("phrase, expected", [
    ("department names", ["Department"]),
    ("joining dates", ["Joining_Date"]),
    ("missing salary values", ["Annual_Salary"]),
    ("salaries", ["Annual_Salary"]),
    ("employee names", ["Employee_Name"]),
    ("locations", ["Location"]),
    ("emails", ["Email"]),
    ("the weather", []),
])
def test_match_columns(phrase, expected):
    assert nl.match_columns(phrase, COLUMNS) == expected


@pytest.fixture
def df():
    n = 20
    return pd.DataFrame({
        "Employee_ID": [f"E{i}" for i in range(n)],
        "Department": (["Finance"] * 8 + ["HR"] * 8 + ["FINANCE", "hr", "Finance", "HR"])[:n],
        "Joining_Date": (["2023-01-15", "25/04/2023", "05/04/2023", "", "2022-02-01"] * 4)[:n],
        "Annual_Salary": (["₹50,000", "", "52000", "61000", "TBD"] * 4)[:n],
        "Location": (["Pune ", "Pune", "Delhi", "Delhi"] * 5)[:n],
    })


def test_the_example_request(df):
    plan = nl.plan_offline(
        "Clean this employee dataset. Standardize department names, remove exact duplicate records, convert joining "
        "dates to DD-MM-YYYY format, and flag missing salary values. Do not delete any records.",
        list(df.columns), detect_issues(df))
    actions = {(o.action, o.column) for o in plan.operations}
    assert plan.forbid_row_deletion
    assert ("standardize_categories", "Department") in actions
    assert ("standardize_date", "Joining_Date") in actions
    assert ("suggest_missing_value_action", "Annual_Salary") in actions
    assert ("remove_exact_duplicates", None) not in actions  # user said not to delete
    assert any("not to delete" in u for u in plan.unsupported_requests)
    date_op = next(o for o in plan.operations if o.action == "standardize_date")
    assert date_op.date_format == "DD-MM-YYYY"
    miss = next(o for o in plan.operations if o.action == "suggest_missing_value_action")
    assert miss.missing_strategy == "flag_for_review"


def test_inventing_values_is_refused(df):
    plan = nl.plan_offline("Fill missing salaries with the average", list(df.columns), detect_issues(df))
    assert plan.operations == []
    assert "invents data" in plan.unsupported_requests[0]


def test_unknown_requests_are_reported(df):
    plan = nl.plan_offline("Translate everything to French", list(df.columns), detect_issues(df))
    assert plan.operations == [] and "not recognised" in plan.unsupported_requests[0]


def test_remove_duplicates_and_case_and_trim(df):
    plan = nl.plan_offline("remove duplicates; make department upper case; trim spaces in location",
                           list(df.columns), detect_issues(df))
    actions = {(o.action, o.column, o.case_style) for o in plan.operations}
    assert ("remove_exact_duplicates", None, None) in actions
    assert ("standardize_case", "Department", "upper") in actions
    assert ("trim_whitespace", "Location", None) in actions


def test_day_first_answer_is_taken_from_the_request(df):
    plan = nl.plan_offline("convert joining dates to YYYY-MM-DD, they are day first", list(df.columns), detect_issues(df))
    op = next(o for o in plan.operations if o.action == "standardize_date")
    assert op.date_order == "day_first" and op.date_format == "YYYY-MM-DD"


def test_plan_passes_through_the_validator(df):
    issues = detect_issues(df)
    plan = nl.plan_offline("standardize department names and flag outliers in the weather", list(df.columns), issues)
    result = validate_analysis(nl.plan_to_analysis(plan), df, issues, source="nl", id_prefix="N")
    assert [r.id for r in result.accepted] == ["N001"]
    assert result.accepted[0].action == "standardize_categories"
    assert result.accepted[0].mapping == {"FINANCE": "Finance", "hr": "HR"}


def test_ai_planner_drops_deletion_when_forbidden(monkeypatch, df):
    from modules.schemas import AIRecommendation

    op = AIRecommendation(column=None, issue="dups", related_issue_ids=[], action="remove_exact_duplicates", mapping=None,
                          case_style=None, date_format=None, date_order=None, missing_strategy=None, validation_rule=None,
                          allowed_values=None, reason="r", confidence=0.9, requires_approval=True,
                          needs_human_input=False, question_for_user=None)
    fake_plan = NLPlan(understood_request="x", operations=[op], forbid_row_deletion=True, unsupported_requests=[],
                       clarifications=[])

    class FakeProvider:
        def call(self, system, user, schema):
            assert schema is NLPlan and "Cleaning request" in user
            return fake_plan

    plan = nl.plan_with_ai("remove duplicates but do not delete anything", {"columns": []}, FakeProvider())
    assert plan.operations == []


def test_nothing_to_standardise_is_explained_not_rejected():
    df = pd.DataFrame({"Region": ["North", "South"] * 10})
    plan = nl.plan_offline("standardize region names", list(df.columns), detect_issues(df))
    assert plan.operations == [] and plan.unsupported_requests == []
    assert "nothing to standardise" in plan.clarifications[0]
