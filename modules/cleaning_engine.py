"""The cleaning engine: apply approved recommendations with plain, tested Python.

Every supported action has one function here. Each function:

* receives a **copy** of the data and the recommendation's parameters;
* changes only what its action describes, never guessing a value;
* returns what it changed, so every edit can be traced.

``apply_plan()`` runs the approved recommendations in a fixed, safe order,
always starting from the original data (so re-running after changing a
decision never stacks changes), and returns the cleaned table plus two logs:

* a **transformation log**: one row per step (what, why, how many);
* a **change log**: one row per changed cell (row, column, old value, new value).

Flag-type actions never change values: they add a clearly named flag column.
Rows are only ever removed by ``remove_exact_duplicates``, and only when the
user approved it. Row labels from the original file are kept, so any cleaned
row can be traced back (Excel row number = label + 2).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from modules.date_analysis import analyse_dates
from modules.issue_detector import Issue
from modules.schemas import SOURCE_LABELS, Recommendation
from modules.type_inference import classify_value, is_missing
from modules.value_parsing import to_number

# Value fixes first, then removals, then flags (so flags see cleaned values).
ACTION_ORDER = [
    "trim_whitespace", "standardize_case", "standardize_categories", "convert_to_numeric", "standardize_date",
    "suggest_missing_value_action", "remove_exact_duplicates", "flag_possible_duplicate", "flag_outliers",
    "validate_column_values",
]
DATE_FORMATS = {"YYYY-MM-DD": "%Y-%m-%d", "DD-MM-YYYY": "%d-%m-%Y", "MM/DD/YYYY": "%m/%d/%Y",
                "DD/MM/YYYY": "%d/%m/%Y", "DD-Mon-YYYY": "%d-%b-%Y"}
FLAG_PREFIX = "Flag: "
_EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
_SPACES = re.compile(r"\s+")


@dataclass
class StepResult:
    """What one transformation did."""

    df: pd.DataFrame
    changed: pd.Series | None = None  # boolean mask over df.index: cells changed in rec.column
    before: pd.Series | None = None  # the column before the step (for the change log)
    rows_removed: list = field(default_factory=list)
    flag_column: str | None = None
    flagged: int = 0
    note: str = ""


@dataclass
class CleaningResult:
    df: pd.DataFrame
    log: pd.DataFrame  # transformation log, one row per step
    changes: pd.DataFrame  # cell-level change log
    skipped: list[tuple[str, str]]  # (recommendation id, reason)
    applied_ids: list[str]
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    @property
    def flag_columns(self) -> list[str]:
        return [c for c in self.df.columns if c.startswith(FLAG_PREFIX)]


# ---------------------------------------------------------------------------
# Value-level helpers (pure functions on single values)
# ---------------------------------------------------------------------------

def tidy_spaces(value: object) -> object:
    """'  Pune  City ' -> 'Pune City'. Non-text values are returned unchanged."""
    return _SPACES.sub(" ", value.strip()) if isinstance(value, str) else value


def apply_case(value: object, style: str) -> object:
    if not isinstance(value, str) or is_missing(value):
        return value
    text = tidy_spaces(value)
    if style == "upper":
        return text.upper()
    if style == "lower":
        return text.lower()
    if style == "sentence":
        return text[:1].upper() + text[1:].lower()
    # Title case that handles hyphens and name prefixes: "o'brien-smith" -> "O'Brien-Smith",
    # while contractions stay lower-case after the apostrophe: "don't" -> "Don't".
    titled = re.sub(r"[A-Za-z]+", lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), text)
    return re.sub(r"\b([A-Za-z]{2,}')([A-Z])", lambda m: m.group(1) + m.group(2).lower(), titled)


def _is_null(v: object) -> bool:
    """True for None/NaN/NaT only (not for placeholder strings such as 'N/A')."""
    if v is None:
        return True
    try:
        return not isinstance(v, str) and bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def _is_num(v: object) -> bool:
    return isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_))


def _values_differ(a: object, b: object) -> bool:
    """Did a cell change? Text '50000' -> number 50000 counts as a change; 45000 -> 45000.0 does not."""
    if _is_null(a) or _is_null(b):
        return _is_null(a) != _is_null(b)
    if _is_num(a) and _is_num(b):
        return float(a) != float(b)
    if type(a) is not type(b):
        return True
    return a != b


# ---------------------------------------------------------------------------
# One function per action
# ---------------------------------------------------------------------------

def _map_column(df: pd.DataFrame, column: str, func) -> StepResult:
    before = df[column].copy()
    after = before.map(func)
    changed = pd.Series([_values_differ(a, b) for a, b in zip(before, after)], index=df.index)
    df[column] = after
    return StepResult(df, changed=changed, before=before)


def trim_whitespace(df: pd.DataFrame, rec: Recommendation, **_) -> StepResult:
    return _map_column(df, rec.column, tidy_spaces)


def standardize_case(df: pd.DataFrame, rec: Recommendation, **_) -> StepResult:
    return _map_column(df, rec.column, lambda v: apply_case(v, rec.case_style or "title"))


def standardize_categories(df: pd.DataFrame, rec: Recommendation, **_) -> StepResult:
    mapping = rec.mapping
    return _map_column(df, rec.column, lambda v: mapping.get(str(v), v) if not is_missing(v) else v)


def convert_to_numeric(df: pd.DataFrame, rec: Recommendation, **_) -> StepResult:
    """Convert values that parse unambiguously. Anything else is left exactly as it was."""
    def convert(v: object) -> object:
        if is_missing(v) or isinstance(v, bool):
            return v
        n = to_number(v)
        if n is None:
            return v
        return int(n) if float(n).is_integer() and abs(n) < 2**53 else n

    result = _map_column(df, rec.column, convert)
    remaining = int(df[rec.column].map(lambda v: not is_missing(v) and not isinstance(v, (int, float))).sum())
    if remaining:
        result.note = f"{remaining} value(s) could not be converted and were left unchanged."
    return result


def standardize_date(df: pd.DataFrame, rec: Recommendation, **_) -> StepResult:
    """Rewrite every *valid* date in the chosen format. Invalid and unresolved ambiguous dates are untouched."""
    analysis = analyse_dates(df[rec.column], assume_order=rec.date_order)
    fmt = DATE_FORMATS[rec.date_format or "YYYY-MM-DD"]
    new_values = {i: v.value.strftime(fmt) for i, v in analysis.values.items() if v.status == "valid"}
    result = _map_column(df, rec.column, lambda v: v)  # identity, to capture "before"
    df[rec.column] = [new_values.get(i, v) for i, v in df[rec.column].items()]
    result.changed = pd.Series([_values_differ(a, b) for a, b in zip(result.before, df[rec.column])], index=df.index)
    left = len(analysis.rows_with("ambiguous")) + len(analysis.rows_with("invalid")) + len(analysis.rows_with("out_of_range"))
    if left:
        result.note = f"{left} date(s) were invalid or still ambiguous and were left unchanged."
    return result


def suggest_missing_value_action(df: pd.DataFrame, rec: Recommendation, **_) -> StepResult:
    """Handle gaps without inventing data.

    flag_for_review / look_up_from_source: add a flag column, values untouched.
    leave_blank: turn placeholder text ('N/A', 'null', '-') into real blanks.
    mark_as_unknown: write 'Unknown' into gaps of a text column (never numbers or dates).
    """
    col = rec.column
    missing = df[col].map(is_missing).astype(bool)
    strategy = rec.missing_strategy or "flag_for_review"
    if strategy == "leave_blank":
        return _map_column(df, col, lambda v: None if is_missing(v) else v)
    if strategy == "mark_as_unknown":
        kinds = {classify_value(v) for v in df.loc[~missing, col]}
        if kinds & {"number", "formatted_number", "date"}:
            strategy = "flag_for_review"  # 'Unknown' would corrupt a numeric/date column
        else:
            return _map_column(df, col, lambda v: "Unknown" if is_missing(v) else v)
    name = f"{FLAG_PREFIX}{col} missing"
    df[name] = np.where(missing, "Missing", "")
    note = "Numeric/date column: flagged instead of writing 'Unknown'." if rec.missing_strategy == "mark_as_unknown" else ""
    return StepResult(df, flag_column=name, flagged=int(missing.sum()), note=note)


def remove_exact_duplicates(df: pd.DataFrame, rec: Recommendation, original: pd.DataFrame | None = None,
                            **_) -> StepResult:
    """Drop rows that were identical to an earlier row **in the original data**, keeping the first.

    Duplicates are judged on the original values on purpose: rows that only
    became identical because of other cleaning steps (e.g. 'ASHA RAO' vs
    'Asha Rao') are *possible* duplicates, which are flagged, never deleted.
    """
    source = original if original is not None else df
    data_cols = [c for c in source.columns if not c.startswith(FLAG_PREFIX)]
    dup = source[data_cols].astype(str).duplicated(keep="first")
    removed = [r for r in source.index[dup] if r in df.index]
    return StepResult(df.drop(index=removed), rows_removed=removed)


def flag_possible_duplicate(df: pd.DataFrame, rec: Recommendation, issues: dict[str, Issue] | None = None, **_) -> StepResult:
    """Label likely duplicates with a group number. Uses the groups found by the issue detector."""
    groups: list[list] = []
    for issue in (issues or {}).values():
        if issue.id not in rec.related_issue_ids:
            continue
        if issue.check == "possible_duplicates":
            groups += issue.details.get("groups", [])
        elif issue.check == "duplicate_key_values" and issue.column in df.columns:
            col = df[issue.column].map(str)
            for value in issue.details.get("duplicate_values", []):
                groups.append(list(col.index[col == value]))
    name = f"{FLAG_PREFIX}possible duplicate" + (f" ({rec.column})" if rec.column else "")
    labels = pd.Series("", index=df.index, dtype=object)
    n = 0
    for g in groups:
        members = [r for r in g if r in df.index]
        if len(members) > 1:
            n += 1
            labels.loc[members] = labels.loc[members].map(lambda s: f"{s}, G{n}" if s else f"G{n}")
    df[name] = labels
    return StepResult(df, flag_column=name, flagged=int((labels != "").sum()))


def flag_outliers(df: pd.DataFrame, rec: Recommendation, issues: dict[str, Issue] | None = None, **_) -> StepResult:
    """Flag values outside the detector's Tukey fences (recomputed on the current values)."""
    from config import settings

    col = rec.column
    numbers = pd.to_numeric(df[col].map(to_number), errors="coerce")
    valid = numbers.dropna()
    name = f"{FLAG_PREFIX}{col} outlier"
    flags = pd.Series("", index=df.index, dtype=object)
    if len(valid) >= settings.OUTLIER_MIN_VALUES:
        q1, q3 = valid.quantile([0.25, 0.75])
        k = settings.OUTLIER_IQR_MULTIPLIER
        low, high = q1 - k * (q3 - q1), q3 + k * (q3 - q1)
        flags[numbers < low] = "Unusually low"
        flags[numbers > high] = "Unusually high"
    df[name] = flags
    return StepResult(df, flag_column=name, flagged=int((flags != "").sum()))


def _breaks_rule(value: object, rule: str, allowed: set[str] | None) -> bool:
    if rule == "not_empty":
        return is_missing(value)
    if is_missing(value):
        return False  # gaps are handled by the missing-value action
    if rule == "email":
        return not _EMAIL.match(str(value).strip())
    if rule == "is_number":
        return to_number(value) is None
    if rule == "non_negative":
        n = to_number(value)
        return n is not None and n < 0
    if rule == "allowed_values":
        return str(value).strip() not in (allowed or set())
    return False


def validate_column_values(df: pd.DataFrame, rec: Recommendation, issues: dict[str, Issue] | None = None, **_) -> StepResult:
    """Flag values that break a rule. Values are never changed: the right value is unknown."""
    col, rule = rec.column, rec.validation_rule or "not_empty"
    if rule == "valid_date":
        analysis = analyse_dates(df[col])
        bad_rows = set(analysis.rows_with("invalid") + analysis.rows_with("out_of_range"))
        mask = pd.Series([i in bad_rows for i in df.index], index=df.index)
    elif rule == "consistent_type":
        rows = {r for i in (issues or {}).values() if i.id in rec.related_issue_ids for r in i.rows}
        mask = pd.Series([i in rows for i in df.index], index=df.index)
    else:
        allowed = set(rec.allowed_values or [])
        mask = df[col].map(lambda v: _breaks_rule(v, rule, allowed)).astype(bool)
    label = {"email": "invalid email", "is_number": "not a number", "non_negative": "negative",
             "valid_date": "invalid date", "not_empty": "empty", "allowed_values": "not allowed",
             "consistent_type": "unexpected type"}[rule]
    name = f"{FLAG_PREFIX}{col} {label}"
    df[name] = np.where(mask, label.capitalize(), "")
    return StepResult(df, flag_column=name, flagged=int(mask.sum()))


TRANSFORMS = {
    "trim_whitespace": trim_whitespace,
    "standardize_case": standardize_case,
    "standardize_categories": standardize_categories,
    "convert_to_numeric": convert_to_numeric,
    "standardize_date": standardize_date,
    "suggest_missing_value_action": suggest_missing_value_action,
    "remove_exact_duplicates": remove_exact_duplicates,
    "flag_possible_duplicate": flag_possible_duplicate,
    "flag_outliers": flag_outliers,
    "validate_column_values": validate_column_values,
}


# ---------------------------------------------------------------------------
# Running steps and plans
# ---------------------------------------------------------------------------

def is_blocked(rec: Recommendation) -> str | None:
    """Reason a recommendation cannot run yet, or None."""
    if rec.action == "standardize_date" and rec.needs_human_input and rec.date_order is None:
        return "ambiguous dates need a day-first / month-first choice"
    if rec.action == "standardize_categories" and not rec.mapping:
        return "the mapping is empty"
    return None


def run_step(df: pd.DataFrame, rec: Recommendation, issues: dict[str, Issue] | None = None,
             original: pd.DataFrame | None = None) -> StepResult:
    """Run one recommendation on a *copy* of ``df``. ``original`` is the untouched upload."""
    if rec.column is not None and rec.column not in df.columns:
        raise ValueError(f"column '{rec.column}' is not in the data")
    return TRANSFORMS[rec.action](df.copy(), rec, issues=issues or {}, original=original)


def _show(v: object) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "(blank)"
    s = str(v)
    return repr(s) if s != s.strip() else s


def preview_step(df: pd.DataFrame, rec: Recommendation, issues: dict[str, Issue] | None = None,
                 limit: int = 50) -> tuple[pd.DataFrame, StepResult]:
    """Before/after table for one recommendation (affected rows only)."""
    result = run_step(df, rec, issues)
    if result.changed is not None:
        rows = result.changed[result.changed].index[:limit]
        table = pd.DataFrame({"Row #": rows + 2, "Before": [_show(result.before[r]) for r in rows],
                              "After": [_show(result.df.at[r, rec.column]) for r in rows]})
    elif result.rows_removed:
        table = df.loc[result.rows_removed[:limit]].copy()
        table.insert(0, "Row #", table.index + 2)
        table.insert(1, "Result", "Removed")
    elif result.flag_column:
        flagged = result.df[result.df[result.flag_column] != ""]
        cols = ([rec.column] if rec.column else list(df.columns[:3])) + [result.flag_column]
        table = flagged[cols].head(limit).copy()
        table.insert(0, "Row #", table.index + 2)
    else:
        table = pd.DataFrame()
    return table, result


def affected_count(result: StepResult) -> int:
    if result.changed is not None:
        return int(result.changed.sum())
    if result.rows_removed:
        return len(result.rows_removed)
    return result.flagged


def _params(rec: Recommendation) -> str:
    parts = []
    if rec.mapping:
        parts.append("; ".join(f"{_show(k)} → {v}" for k, v in rec.mapping.items()))
    for name in ("case_style", "date_format", "date_order", "missing_strategy", "validation_rule"):
        value = getattr(rec, name)
        if value:
            parts.append(f"{name}={value}")
    return " | ".join(parts)


def apply_plan(original: pd.DataFrame, recommendations: list[Recommendation],
               issues: list[Issue] | None = None, allow_row_deletion: bool = True) -> CleaningResult:
    """Apply every approved, unblocked recommendation, starting from the original data.

    ``allow_row_deletion=False`` (e.g. the user said "do not delete any records")
    skips every step that would remove rows, even if it was approved.
    """
    issues_by_id = {i.id: i for i in issues or []}
    df = original.copy(deep=True)
    log_rows, change_rows, skipped, applied = [], [], [], []

    approved = [r for r in recommendations if r.decision == "approved"]
    for r in recommendations:
        if r.decision != "approved":
            skipped.append((r.id, "rejected by you" if r.decision == "rejected" else "not approved"))
    approved.sort(key=lambda r: (ACTION_ORDER.index(r.action), r.id))

    for step, rec in enumerate(approved, start=1):
        reason = is_blocked(rec)
        if not allow_row_deletion and rec.action == "remove_exact_duplicates":
            reason = "you asked not to delete any records"
        if reason:
            skipped.append((rec.id, reason))
            continue
        try:
            result = run_step(df, rec, issues_by_id, original=original)
        except Exception as exc:  # one failing step must not lose the others
            skipped.append((rec.id, f"failed: {exc}"))
            continue
        df = result.df
        applied.append(rec.id)
        examples = []
        if result.changed is not None:
            for r in result.changed[result.changed].index:
                change_rows.append({"Step": step, "Recommendation": rec.id, "Row #": int(r) + 2, "Column": rec.column,
                                    "Original value": _show(result.before[r]), "New value": _show(df.at[r, rec.column]),
                                    "Transformation": rec.action})
            examples = [f"{c['Original value']} → {c['New value']}" for c in change_rows[-int(result.changed.sum()):][:3]] \
                if result.changed.any() else []
        for r in result.rows_removed:
            change_rows.append({"Step": step, "Recommendation": rec.id, "Row #": int(r) + 2, "Column": "(entire row)",
                                "Original value": "row present", "New value": "row removed (exact duplicate)",
                                "Transformation": rec.action})
        log_rows.append({
            "Step": step, "Recommendation": rec.id, "Column": rec.column or "(whole rows)", "Issue": rec.issue,
            "Transformation": rec.action, "Parameters": _params(rec), "Source": SOURCE_LABELS[rec.source],
            "Confidence": rec.confidence, "Approval": "Approved by user", "Cells changed": int(result.changed.sum()) if result.changed is not None else 0,
            "Rows removed": len(result.rows_removed), "Rows flagged": result.flagged,
            "Flag column": result.flag_column or "", "Examples": " · ".join(examples), "Notes": result.note,
        })

    log = pd.DataFrame(log_rows, columns=["Step", "Recommendation", "Column", "Issue", "Transformation", "Parameters",
                                          "Source", "Confidence", "Approval", "Cells changed", "Rows removed",
                                          "Rows flagged", "Flag column", "Examples", "Notes"])
    changes = pd.DataFrame(change_rows, columns=["Step", "Recommendation", "Row #", "Column", "Original value",
                                                 "New value", "Transformation"])
    return CleaningResult(df=df, log=log, changes=changes, skipped=skipped, applied_ids=applied)
