"""Reusable cleaning templates.

A template is the approved plan from one cleaning session, saved so it can be
re-applied to next month's file (or to many files at once). It stores
*operations by column name* with their parameters (mappings, formats,
strategies), not data.

Re-applying is safe by construction: template steps are converted back into
``AIRecommendation`` objects and go through the same validator as AI output,
so a step whose column is missing, whose mapping values do not occur, or
which would change nothing is rejected with a reason instead of being forced.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from modules.schemas import AIAnalysis, AIRecommendation, MappingPair, Recommendation

TEMPLATE_VERSION = 1


class CleaningTemplate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    version: int = TEMPLATE_VERSION
    source_file: str | None = None
    key_columns: list[str] = Field(default_factory=list)
    allow_row_deletion: bool = True
    steps: list[AIRecommendation]


def from_recommendations(name: str, recs: list[Recommendation], description: str = "", source_file: str | None = None,
                         key_columns: list[str] | None = None, allow_row_deletion: bool = True) -> CleaningTemplate:
    """Build a template from the *approved* recommendations of a session."""
    steps = []
    for r in recs:
        if r.decision != "approved":
            continue
        steps.append(AIRecommendation(
            column=r.column, issue=r.issue, related_issue_ids=[], action=r.action,
            mapping=[MappingPair(from_value=k, to_value=v) for k, v in r.mapping.items()] or None,
            case_style=r.case_style, date_format=r.date_format, date_order=r.date_order,
            missing_strategy=r.missing_strategy, validation_rule=r.validation_rule, allowed_values=r.allowed_values,
            reason=r.reason or f"From template '{name}'.", confidence=r.confidence, requires_approval=True,
            needs_human_input=False, question_for_user=None,
        ))
    return CleaningTemplate(name=name, description=description, source_file=source_file,
                            key_columns=key_columns or [], allow_row_deletion=allow_row_deletion, steps=steps)


def to_json(template: CleaningTemplate) -> str:
    return template.model_dump_json(indent=2)


def from_json(text: str | bytes) -> CleaningTemplate:
    """Parse and validate a template file. Raises pydantic.ValidationError if it is malformed."""
    return CleaningTemplate.model_validate_json(text)


def to_analysis(template: CleaningTemplate) -> AIAnalysis:
    """Wrap template steps so ``recommendation_validator`` can check them against new data."""
    return AIAnalysis(dataset_description=f"Template: {template.name}", columns=[],
                      recommendations=template.steps, warnings=[])
