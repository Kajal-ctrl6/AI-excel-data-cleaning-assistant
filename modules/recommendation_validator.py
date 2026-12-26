"""Check every AI recommendation against the real data before a user sees it.

The JSON schema guarantees the *shape* of the AI's answer. This module checks
its *substance*:

* the column exists (minor name differences are fixed, with a note);
* the action has the parameters it needs (a mapping, a case style, ...);
* mappings only use values that really occur, never map to blank, and have
  no chains or cycles;
* the action makes sense for the column (no numeric conversion of names);
* ambiguous dates are never resolved without the user;
* risky actions always require approval.

It also computes, in Python, how many rows each recommendation affects and a
few "before → after" examples, so the numbers shown never come from the AI.
Recommendations that cannot be repaired are rejected with a reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from modules import cleaning_engine
from modules.date_analysis import analyse_dates
from modules.issue_detector import Issue
from modules.schemas import AIAnalysis, AIRecommendation, Recommendation
from modules.type_inference import is_missing
from modules.value_parsing import to_number

ROW_LEVEL_ACTIONS = {"remove_exact_duplicates", "flag_possible_duplicate"}
# Only these may skip approval; everything that changes values needs a human yes.
SAFE_ACTIONS = {"trim_whitespace"}
REQUIRED = {
    "standardize_categories": "mapping",
    "standardize_case": "case_style",
    "standardize_date": "date_format",
    "suggest_missing_value_action": "missing_strategy",
    "validate_column_values": "validation_rule",
}


@dataclass
class ValidationResult:
    accepted: list[Recommendation] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)  # (description, reason)


def _norm_ws(s: str) -> str:
    return " ".join(s.split())


def _resolve_column(name: str | None, df: pd.DataFrame, notes: list[str]) -> str | None:
    if name is None or name in df.columns:
        return name
    matches = [c for c in df.columns if _norm_ws(c).casefold() == _norm_ws(name).casefold()]
    if len(matches) == 1:
        notes.append(f"Column name '{name}' corrected to '{matches[0]}'.")
        return matches[0]
    raise ValueError(f"column '{name}' does not exist")


def _clean_mapping(pairs, series: pd.Series, notes: list[str]) -> dict[str, str]:
    present = series[~series.map(is_missing).astype(bool)].map(str)
    existing = set(present.unique())
    by_trim: dict[str, list[str]] = {}
    for v in existing:
        by_trim.setdefault(v.strip(), []).append(v)

    mapping: dict[str, str] = {}
    for pair in pairs:
        src, dst = pair.from_value, pair.to_value
        if src not in existing:
            candidates = by_trim.get(src.strip(), [])
            if len(candidates) == 1:
                src = candidates[0]
            else:
                notes.append(f"Dropped '{pair.from_value}' → '{dst}': '{pair.from_value}' does not occur in the column.")
                continue
        if is_missing(dst):
            notes.append(f"Dropped '{src}' → blank: mapping a value to blank would delete information.")
            continue
        if src == dst:
            continue
        mapping[src] = dst

    # Resolve chains (A→B, B→C becomes A→C) and refuse cycles.
    resolved = {}
    for src in mapping:
        seen, dst = {src}, mapping[src]
        while dst in mapping and dst not in seen:
            seen.add(dst)
            dst = mapping[dst]
        if dst in seen:
            notes.append(f"Dropped '{src}': its mapping forms a cycle.")
            continue
        resolved[src] = dst
    new_targets = sorted({d for d in resolved.values() if d not in existing})
    if new_targets:
        notes.append("Introduces value(s) not currently in the column: " + ", ".join(f"'{t}'" for t in new_targets) + ".")
    return resolved


def _impact(rec: Recommendation, df: pd.DataFrame, issues_by_id: dict[str, Issue]) -> tuple[int, list[str]]:
    """Rows affected and a few 'before → after' examples, by running the real cleaning step on a copy."""
    table, result = cleaning_engine.preview_step(df, rec, issues_by_id, limit=5)
    n = cleaning_engine.affected_count(result)
    if "Before" in table.columns:
        examples = [f"{b} → {a}" for b, a in zip(table["Before"], table["After"])]
    elif result.rows_removed:
        examples = [f"{n} repeated row(s) removed, first copy kept"]
    elif result.flag_column:
        examples = [f"row {r}: {v}" for r, v in zip(table["Row #"], table[result.flag_column])]
    else:
        examples = []
    if result.note:
        examples.append(result.note)
    return n, examples


def _to_recommendation(ai: AIRecommendation, rid: str, source: str, df: pd.DataFrame,
                       issues_by_id: dict[str, Issue]) -> Recommendation:
    notes: list[str] = []
    column = _resolve_column(ai.column, df, notes)
    if column is None and ai.action not in ROW_LEVEL_ACTIONS:
        raise ValueError(f"{ai.action} needs a column")

    rec = Recommendation(
        id=rid, source=source, column=column, issue=ai.issue,
        related_issue_ids=[i for i in ai.related_issue_ids if i in issues_by_id],
        action=ai.action, case_style=ai.case_style, date_format=ai.date_format, date_order=ai.date_order,
        missing_strategy=ai.missing_strategy, validation_rule=ai.validation_rule, allowed_values=ai.allowed_values,
        reason=ai.reason, confidence=ai.confidence, requires_approval=ai.requires_approval,
        needs_human_input=ai.needs_human_input, question_for_user=ai.question_for_user,
    )

    # Templates and plain-English plans arrive without issue IDs for *this* data: link them by
    # column and action, so flags can use the groups and rows the detector found.
    if not rec.related_issue_ids:
        rec.related_issue_ids = [i.id for i in issues_by_id.values()
                                 if i.column == column and i.suggested_action == ai.action]

    # Required parameters
    if ai.action == "standardize_categories":
        rec.mapping = _clean_mapping(ai.mapping or [], df[column], notes)
        if not rec.mapping:
            raise ValueError("no usable mapping pairs remain")
    elif REQUIRED.get(ai.action) and getattr(rec, REQUIRED[ai.action]) is None:
        if ai.action == "standardize_date":
            rec.date_format = "YYYY-MM-DD"
            notes.append("No target date format given; defaulted to YYYY-MM-DD (ISO), which you can change.")
        else:
            raise ValueError(f"{ai.action} is missing its '{REQUIRED[ai.action]}' setting")
    if rec.validation_rule == "allowed_values" and not rec.allowed_values:
        raise ValueError("allowed_values rule given without a list of allowed values")

    # Does the action fit the column?
    if ai.action == "convert_to_numeric":
        present = df[column][~df[column].map(is_missing).astype(bool)]
        share = present.map(lambda v: to_number(v) is not None).mean() if len(present) else 0
        if share < 0.5:
            raise ValueError(f"only {share:.0%} of '{column}' converts to numbers")
    if ai.action == "remove_exact_duplicates" and not df.astype(str).duplicated().any():
        raise ValueError("there are no exact duplicate rows")
    if ai.action == "standardize_date":
        analysis = analyse_dates(df[column])
        ambiguous = analysis.rows_with("ambiguous")
        if ambiguous:
            if rec.date_order is not None:
                notes.append(f"The AI chose {rec.date_order.replace('_', '-')} for {len(ambiguous)} ambiguous date(s), "
                             "but the data does not prove it. Please confirm.")
            rec.needs_human_input = True
            rec.question_for_user = rec.question_for_user or \
                "Are ambiguous dates such as 05/04/2023 day-first (5 April) or month-first (4 May)?"
        if not analysis.date_patterns:
            raise ValueError(f"'{column}' contains no recognisable dates")

    # Policy: risky actions always need approval; confidence capped when data had to be repaired.
    if ai.action not in SAFE_ACTIONS:
        if not rec.requires_approval:
            notes.append("Approval required by app policy for this action.")
        rec.requires_approval = True
    if any(n.startswith("Dropped") for n in notes):
        rec.confidence = min(rec.confidence, 0.8)
    if rec.needs_human_input and not rec.question_for_user:
        rec.question_for_user = "Please review before approving."

    rec.affected_rows, rec.examples = _impact(rec, df, issues_by_id)
    rec.validation_notes = notes
    return rec


def validate_analysis(analysis: AIAnalysis, df: pd.DataFrame, issues: list[Issue],
                      source: str = "ai", id_prefix: str = "R") -> ValidationResult:
    """Validate and repair every recommendation; reject the ones that cannot be repaired."""
    issues_by_id = {i.id: i for i in issues}
    result = ValidationResult()
    seen: dict[tuple, Recommendation] = {}
    for ai in analysis.recommendations:
        label = f"{ai.action} on '{ai.column}'" if ai.column else ai.action
        try:
            rec = _to_recommendation(ai, f"R{len(result.accepted) + 1:03d}", source, df, issues_by_id)
        except ValueError as exc:
            result.rejected.append((label, str(exc)))
            continue
        # A step waiting for an answer (e.g. every date is ambiguous) changes nothing *yet*: keep the question.
        waiting = cleaning_engine.is_blocked(rec) is not None
        if rec.affected_rows == 0 and not waiting and rec.action not in {"suggest_missing_value_action"}:
            result.rejected.append((label, "it would not change or flag any row"))
            continue
        # Merge exact repeats of the same action on the same column (keep the more confident one).
        key = (rec.action, rec.column, tuple(sorted(rec.mapping.items())), rec.validation_rule, rec.case_style)
        if key in seen:
            result.rejected.append((label, "duplicate of an earlier recommendation"))
            continue
        seen[key] = rec
        result.accepted.append(rec)
    for n, rec in enumerate(result.accepted, start=1):
        rec.id = f"{id_prefix}{n:03d}"
    return result
