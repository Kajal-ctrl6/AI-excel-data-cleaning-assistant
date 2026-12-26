"""Pydantic models: the contract between the AI and the rest of the app.

Two groups of models live here:

* **AI response models** (``AIAnalysis`` and friends) describe the only JSON
  the model is allowed to return. They are sent to the API as a strict JSON
  schema, and every response is validated against them again on arrival.
  They are designed for strict structured outputs: no free-form dictionaries
  (mappings are lists of from/to pairs), and optional values are explicit
  ``null``.
* **Internal models** (``Recommendation``) are what the rest of the app works
  with after validation: the AI's suggestion plus facts that Python computed
  itself (rows affected, validation notes) and the user's decision.

Note what is *not* possible in the schema: there is no field for code, no
free-text "operation", and no way to fill missing values with a number. The
action is a fixed ``Literal`` of the ten supported operations.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ActionType = Literal[
    "trim_whitespace",
    "standardize_case",
    "standardize_categories",
    "convert_to_numeric",
    "standardize_date",
    "remove_exact_duplicates",
    "flag_possible_duplicate",
    "suggest_missing_value_action",
    "flag_outliers",
    "validate_column_values",
]
ACTIONS: tuple[str, ...] = ActionType.__args__  # type: ignore[attr-defined]

CaseStyle = Literal["title", "upper", "lower", "sentence"]
DateFormat = Literal["YYYY-MM-DD", "DD-MM-YYYY", "MM/DD/YYYY", "DD/MM/YYYY", "DD-Mon-YYYY"]
DateOrder = Literal["day_first", "month_first"]
# Deliberately no "fill_with_zero" or "fill_with_mean": the app never invents values.
MissingStrategy = Literal["leave_blank", "flag_for_review", "mark_as_unknown", "look_up_from_source"]
ValidationRule = Literal["email", "non_negative", "is_number", "allowed_values", "not_empty", "valid_date", "consistent_type"]

ACTION_DESCRIPTIONS = {
    "trim_whitespace": "Remove leading/trailing spaces and collapse repeated spaces.",
    "standardize_case": "Rewrite text in one capitalisation style (needs case_style).",
    "standardize_categories": "Replace variant spellings with one canonical value (needs mapping).",
    "convert_to_numeric": "Turn number-like text ('₹50,000') into real numbers; unconvertible values are left as they are.",
    "standardize_date": "Rewrite dates in one format (needs date_format; date_order if dates are ambiguous).",
    "remove_exact_duplicates": "Delete rows that are exact copies of an earlier row, keeping the first.",
    "flag_possible_duplicate": "Add a flag column marking likely duplicate records. Deletes nothing.",
    "suggest_missing_value_action": "Decide how to treat gaps (needs missing_strategy). Never fills in invented values.",
    "flag_outliers": "Add a flag column marking extreme or suspicious values. Changes nothing.",
    "validate_column_values": "Add a flag column marking values that break a rule (needs validation_rule).",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MappingPair(_Strict):
    from_value: str = Field(description="A value exactly as it appears in the data.")
    to_value: str = Field(description="The value it should become.")


class ColumnInsight(_Strict):
    column: str = Field(description="Column name exactly as given.")
    meaning: str = Field(description="What the column most likely represents, in plain English.")
    semantic_type: str = Field(description="e.g. 'person name', 'department', 'hire date', 'annual salary (INR)'.")
    expected_data_type: Literal["text", "category", "number", "currency", "date", "boolean", "identifier", "email", "other"]
    inferred_type_is_appropriate: bool
    notes: str = Field(description="Anything notable about this column's quality. Empty string if nothing.")


class AIRecommendation(_Strict):
    """One proposed cleaning step, exactly as the AI returns it."""

    column: str | None = Field(description="Target column, or null for whole-row actions such as duplicates.")
    issue: str = Field(description="Short name of the problem, e.g. 'Inconsistent department names'.")
    related_issue_ids: list[str] = Field(description="IDs of detected issues this addresses, e.g. ['I012'].")
    action: ActionType
    mapping: list[MappingPair] | None = Field(description="Required for standardize_categories, else null.")
    case_style: CaseStyle | None
    date_format: DateFormat | None
    date_order: DateOrder | None = Field(description="Only if the data proves the order; otherwise null and ask the user.")
    missing_strategy: MissingStrategy | None
    validation_rule: ValidationRule | None
    allowed_values: list[str] | None
    reason: str = Field(description="Why this is appropriate, referring to evidence in the profile.")
    confidence: float = Field(ge=0.0, le=1.0)
    requires_approval: bool
    needs_human_input: bool = Field(description="True when the correct answer cannot be known from the data.")
    question_for_user: str | None = Field(description="What the user must decide, if needs_human_input.")


class NLPlan(_Strict):
    """How a plain-English request was translated into supported operations."""

    understood_request: str = Field(description="One-sentence restatement of what the user asked for.")
    operations: list[AIRecommendation] = Field(description="Supported operations that fulfil the request, in order.")
    forbid_row_deletion: bool = Field(description="True if the user said not to delete/remove any records.")
    unsupported_requests: list[str] = Field(description="Parts of the request no supported operation can do, and why.")
    clarifications: list[str] = Field(description="Questions the user must answer before some steps can run.")


class AIAnalysis(_Strict):
    """The complete AI response."""

    dataset_description: str = Field(description="One or two sentences on what this dataset is.")
    columns: list[ColumnInsight]
    recommendations: list[AIRecommendation]
    warnings: list[str] = Field(description="Problems that need a human and no listed action can fix.")


# ---------------------------------------------------------------------------
# Internal model, after validation
# ---------------------------------------------------------------------------

Decision = Literal["pending", "approved", "rejected"]
SOURCE_LABELS = {"ai": "AI", "rules": "Rules", "nl": "Plain English", "template": "Template"}


class Recommendation(BaseModel):
    """A validated recommendation the user can approve, reject or edit."""

    id: str
    source: Literal["ai", "rules", "nl", "template"]
    column: str | None
    issue: str
    related_issue_ids: list[str] = Field(default_factory=list)
    action: ActionType
    mapping: dict[str, str] = Field(default_factory=dict)
    case_style: CaseStyle | None = None
    date_format: DateFormat | None = None
    date_order: DateOrder | None = None
    missing_strategy: MissingStrategy | None = None
    validation_rule: ValidationRule | None = None
    allowed_values: list[str] | None = None
    reason: str = ""
    confidence: float = Field(ge=0.0, le=1.0)
    requires_approval: bool = True
    needs_human_input: bool = False
    question_for_user: str | None = None
    # Computed by Python, never by the AI:
    affected_rows: int = 0
    examples: list[str] = Field(default_factory=list)  # "before → after"
    validation_notes: list[str] = Field(default_factory=list)
    decision: Decision = "pending"

    @field_validator("confidence")
    @classmethod
    def _round(cls, v: float) -> float:
        return round(v, 2)
