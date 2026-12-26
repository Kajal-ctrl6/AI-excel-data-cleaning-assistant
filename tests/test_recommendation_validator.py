"""Tests for modules/recommendation_validator.py: the AI's output is checked against real data."""

import pandas as pd
import pytest

from modules import recommendation_validator as rv
from modules.issue_detector import detect_issues
from modules.schemas import AIAnalysis, AIRecommendation, MappingPair


@pytest.fixture
def df():
    return pd.DataFrame({
        "Dept": ["Finance", "FINANCE", "Fin.", "HR", "Human Resources", "HR"],
        "Salary": ["₹50,000", "45000", "52000", "TBD", "61000", "47000"],
        "Joined": ["2023-01-15", "05/04/2023", "06/07/2023", "2022-03-01", "", "15-Jan-2021"],
        "Name": ["Asha", "Ravi", "Meera", "John", "Sara", "Ravi"],
    })


def rec(**kw) -> AIRecommendation:
    base = dict(column="Dept", issue="x", related_issue_ids=[], action="trim_whitespace", mapping=None,
                case_style=None, date_format=None, date_order=None, missing_strategy=None, validation_rule=None,
                allowed_values=None, reason="r", confidence=0.9, requires_approval=True, needs_human_input=False,
                question_for_user=None)
    base.update(kw)
    return AIRecommendation(**base)


def validate(df, *recs):
    return rv.validate_analysis(AIAnalysis(dataset_description="d", columns=[], recommendations=list(recs),
                                           warnings=[]), df, detect_issues(df))


def test_good_mapping_is_accepted_with_computed_impact(df):
    r = rec(action="standardize_categories",
            mapping=[MappingPair(from_value="FINANCE", to_value="Finance"),
                     MappingPair(from_value="Human Resources", to_value="HR")])
    res = validate(df, r)
    assert len(res.accepted) == 1
    out = res.accepted[0]
    assert out.mapping == {"FINANCE": "Finance", "Human Resources": "HR"}
    assert out.affected_rows == 2  # computed by Python, not taken from the AI
    assert out.requires_approval


def test_mapping_values_that_do_not_exist_are_dropped(df):
    r = rec(action="standardize_categories",
            mapping=[MappingPair(from_value="Marketing", to_value="Sales"),
                     MappingPair(from_value="FINANCE", to_value="Finance")])
    out = validate(df, r).accepted[0]
    assert out.mapping == {"FINANCE": "Finance"}
    assert any("does not occur" in n for n in out.validation_notes)
    assert out.confidence <= 0.8


def test_mapping_to_blank_is_refused(df):
    r = rec(action="standardize_categories", mapping=[MappingPair(from_value="Fin.", to_value="")])
    res = validate(df, r)
    assert not res.accepted and "no usable mapping" in res.rejected[0][1]


def test_mapping_chains_are_resolved(df):
    r = rec(action="standardize_categories",
            mapping=[MappingPair(from_value="Fin.", to_value="FINANCE"),
                     MappingPair(from_value="FINANCE", to_value="Finance")])
    assert validate(df, r).accepted[0].mapping == {"Fin.": "Finance", "FINANCE": "Finance"}


def test_unknown_column_is_rejected_and_near_miss_is_fixed(df):
    res = validate(df, rec(column="Department"), rec(column=" dept "))
    assert res.rejected[0][1] == "column 'Department' does not exist"
    assert res.accepted == [] or res.accepted[0].column == "Dept"


def test_missing_required_parameter(df):
    res = validate(df, rec(action="standardize_case", case_style=None))
    assert "case_style" in res.rejected[0][1]


def test_numeric_conversion_of_text_column_is_rejected(df):
    res = validate(df, rec(column="Name", action="convert_to_numeric"))
    assert "converts to numbers" in res.rejected[0][1]


def test_numeric_conversion_accepted(df):
    out = validate(df, rec(column="Salary", action="convert_to_numeric")).accepted[0]
    assert out.affected_rows == 5 and "₹50,000 → 50000" in out.examples


def test_ambiguous_dates_always_need_the_user(df):
    # The AI tries to choose day-first; the data does not prove it.
    r = rec(column="Joined", action="standardize_date", date_format="YYYY-MM-DD", date_order="day_first",
            needs_human_input=False)
    out = validate(df, r).accepted[0]
    assert out.needs_human_input and out.question_for_user
    assert any("does not prove" in n for n in out.validation_notes)


def test_risky_actions_cannot_skip_approval(df):
    r = rec(action="standardize_categories", requires_approval=False,
            mapping=[MappingPair(from_value="FINANCE", to_value="Finance")])
    out = validate(df, r).accepted[0]
    assert out.requires_approval
    assert validate(df, rec(requires_approval=False, column="Dept")).rejected  # nothing to trim -> rejected


def test_remove_duplicates_without_duplicates_is_rejected(df):
    res = validate(df, rec(column=None, action="remove_exact_duplicates"))
    assert "no exact duplicate" in res.rejected[0][1]


def test_duplicate_recommendations_are_merged(df):
    r = rec(column="Salary", action="convert_to_numeric")
    res = validate(df, r, r)
    assert len(res.accepted) == 1 and "duplicate" in res.rejected[0][1]


def test_unknown_issue_ids_are_removed(df):
    out = validate(df, rec(column="Salary", action="convert_to_numeric", related_issue_ids=["I999"])).accepted[0]
    assert "I999" not in out.related_issue_ids  # unknown IDs dropped (then re-linked by column + action)


def test_schema_refuses_unknown_actions_and_bad_confidence():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        rec(action="run_python")
    with pytest.raises(ValidationError):
        rec(confidence=1.7)
    with pytest.raises(ValidationError):
        AIRecommendation.model_validate({**rec().model_dump(), "code": "import os"})
