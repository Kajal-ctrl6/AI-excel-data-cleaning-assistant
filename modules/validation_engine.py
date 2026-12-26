"""Validate the cleaned dataset against the original and the approved plan.

After cleaning we check, independently of the cleaning code, that:

1. each applied step actually did what it claims (no padded text left after
   trimming, no mapped variants left, no exact duplicates left, ...);
2. no blank cells appeared that were not approved;
3. the row count changed only by the approved duplicate removals;
4. every original column is still present and only flag columns were added;
5. data types look right after conversion;
6. which detected issues are resolved and which remain, and *why* they remain.

Remaining issues are expected: a user may reject a recommendation, or the
correct value may be unknown. They are reported, not treated as failures.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from modules.cleaning_engine import DATE_FORMATS, FLAG_PREFIX, CleaningResult, apply_case
from modules.date_analysis import analyse_dates
from modules.issue_detector import Issue, detect_issues
from modules.schemas import Recommendation
from modules.type_inference import infer_column_type, is_missing


@dataclass
class Check:
    name: str
    status: str  # "pass" | "warn" | "fail"
    detail: str


@dataclass
class ValidationReport:
    checks: list[Check] = field(default_factory=list)
    issues_before: list[Issue] = field(default_factory=list)
    issues_after: list[Issue] = field(default_factory=list)
    issue_status: pd.DataFrame = field(default_factory=pd.DataFrame)  # one row per original issue

    @property
    def passed(self) -> bool:
        return not any(c.status == "fail" for c in self.checks)

    def count(self, status: str) -> int:
        return sum(c.status == status for c in self.checks)


def _data_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if not c.startswith(FLAG_PREFIX)]


def _step_check(rec: Recommendation, cleaned: pd.DataFrame) -> Check:
    """Verify one applied recommendation by looking at the cleaned data only."""
    label = f"{rec.id} {rec.action}" + (f" on '{rec.column}'" if rec.column else "")
    col = cleaned[rec.column] if rec.column else None
    texts = col[col.map(lambda v: isinstance(v, str) and not is_missing(v))] if col is not None else None

    if rec.action == "trim_whitespace":
        bad = int((texts != texts.str.strip()).sum() + texts.str.contains(r"\s{2,}", regex=True).sum())
        return Check(label, "pass" if bad == 0 else "fail", "No stray spaces remain." if bad == 0 else f"{bad} value(s) still have stray spaces.")
    if rec.action == "standardize_case":
        bad = int((texts != texts.map(lambda v: apply_case(v, rec.case_style or "title"))).sum())
        return Check(label, "pass" if bad == 0 else "fail", f"All text is {rec.case_style} case." if bad == 0 else f"{bad} value(s) not in {rec.case_style} case.")
    if rec.action == "standardize_categories":
        left = int(col.map(str).isin(list(rec.mapping)).sum())
        return Check(label, "pass" if left == 0 else "fail",
                     "All mapped variants were replaced." if left == 0 else f"{left} mapped variant(s) remain.")
    if rec.action == "convert_to_numeric":
        present = col[~col.map(is_missing).astype(bool)]
        non_num = int(present.map(lambda v: not isinstance(v, (int, float)) or isinstance(v, bool)).sum())
        return Check(label, "pass" if non_num == 0 else "warn",
                     "Every value is now a number." if non_num == 0 else
                     f"{non_num} value(s) could not be converted and were kept as they were (flag or fix them manually).")
    if rec.action == "standardize_date":
        fmt = DATE_FORMATS[rec.date_format or "YYYY-MM-DD"]
        a = analyse_dates(col, assume_order=rec.date_order)
        wrong_format = [i for i, v in a.values.items() if v.status == "valid" and str(col[i]).strip() != v.value.strftime(fmt)]
        unresolved = len(a.values) - len([v for v in a.values.values() if v.status == "valid"])
        if wrong_format:
            return Check(label, "fail", f"{len(wrong_format)} valid date(s) are not in {rec.date_format} format.")
        return Check(label, "pass" if unresolved == 0 else "warn",
                     f"All valid dates are in {rec.date_format} format." +
                     (f" {unresolved} invalid or ambiguous value(s) were left unchanged." if unresolved else ""))
    if rec.action == "remove_exact_duplicates":
        left = int(cleaned[_data_columns(cleaned)].astype(str).duplicated().sum())
        return Check(label, "pass" if left == 0 else "warn",
                     "No exact duplicate rows remain." if left == 0 else
                     f"{left} row(s) are now identical after other cleaning steps; they were possible duplicates "
                     "originally, so they were flagged rather than deleted.")
    flag_cols = [c for c in cleaned.columns if c.startswith(FLAG_PREFIX) and (rec.column is None or rec.column in c)]
    if rec.action in {"flag_possible_duplicate", "flag_outliers", "validate_column_values"} or \
            (rec.action == "suggest_missing_value_action" and rec.missing_strategy in (None, "flag_for_review", "look_up_from_source")):
        ok = bool(flag_cols)
        return Check(label, "pass" if ok else "fail", "Flag column added; values unchanged." if ok else "Expected flag column is missing.")
    if rec.action == "suggest_missing_value_action":
        if rec.missing_strategy == "mark_as_unknown":
            left = int(col.map(is_missing).sum())
            return Check(label, "pass" if left == 0 else "warn",
                         "Gaps now read 'Unknown'." if left == 0 else f"{left} gap(s) remain (numeric/date columns are only flagged).")
        placeholders = int(col.map(lambda v: isinstance(v, str) and is_missing(v)).sum())
        return Check(label, "pass" if placeholders == 0 else "fail",
                     "Placeholder text such as 'N/A' is now a real blank." if placeholders == 0 else f"{placeholders} placeholder(s) remain.")
    return Check(label, "pass", "Applied.")


def _issue_key(i: Issue) -> tuple:
    return (i.check, i.column)


def validate_cleaning(original: pd.DataFrame, result: CleaningResult, recommendations: list[Recommendation],
                      issues_before: list[Issue], key_columns: list[str] | None = None) -> ValidationReport:
    cleaned = result.df
    report = ValidationReport(issues_before=issues_before)
    applied = [r for r in recommendations if r.id in result.applied_ids]

    # 1. Each step
    for rec in applied:
        report.checks.append(_step_check(rec, cleaned))

    # 2. Unintended blanks
    approved_blanking = {r.column for r in applied if r.action == "suggest_missing_value_action"}
    kept = original.loc[cleaned.index]
    for col in original.columns:
        if col not in cleaned.columns:
            continue
        new_blanks = int((cleaned[col].map(is_missing) & ~kept[col].map(is_missing)).sum())
        if new_blanks:
            status = "warn" if col in approved_blanking else "fail"
            report.checks.append(Check(f"No new blanks in '{col}'", status, f"{new_blanks} cell(s) became blank."))
    if not any(c.name.startswith("No new blanks") for c in report.checks):
        report.checks.append(Check("No unintended blank cells", "pass", "No value was turned into a blank."))

    # 3. Row count
    approved_removals = int(result.log["Rows removed"].sum()) if not result.log.empty else 0
    expected = len(original) - approved_removals
    report.checks.append(Check(
        "Row count", "pass" if len(cleaned) == expected else "fail",
        f"{len(original):,} → {len(cleaned):,} rows" + (f" ({approved_removals} approved duplicate removal(s))." if approved_removals else " (unchanged).")
    ))

    # 4. Columns
    missing_cols = [c for c in original.columns if c not in cleaned.columns]
    extra = [c for c in cleaned.columns if c not in original.columns]
    unexpected = [c for c in extra if not c.startswith(FLAG_PREFIX)]
    if missing_cols or unexpected:
        report.checks.append(Check("Columns", "fail", f"Missing: {missing_cols or 'none'}; unexpected: {unexpected or 'none'}."))
    else:
        report.checks.append(Check("Columns", "pass", f"All {len(original.columns)} original columns kept"
                                   + (f"; {len(extra)} flag column(s) added." if extra else ".")))

    # 5. Data types
    type_changes = []
    for col in original.columns:
        before, after = infer_column_type(original[col]).label, infer_column_type(cleaned[col]).label
        if before != after:
            type_changes.append(f"{col}: {before} → {after}")
    report.checks.append(Check("Data types", "pass",
                               "Type changes: " + "; ".join(type_changes) if type_changes else "No column changed type."))

    # 6. Remaining issues (flag columns are excluded from re-detection)
    report.issues_after = detect_issues(cleaned[_data_columns(cleaned)].reset_index(drop=True), key_columns=key_columns)
    after_by_key = {_issue_key(i): i for i in report.issues_after}
    recs_by_issue: dict[str, list[Recommendation]] = {}
    for r in recommendations:
        for iid in r.related_issue_ids:
            recs_by_issue.setdefault(iid, []).append(r)
    rows = []
    for issue in issues_before:
        after = after_by_key.get(_issue_key(issue))
        related = recs_by_issue.get(issue.id, [])
        applied_here = [r for r in related if r.id in result.applied_ids]
        flagged = any(r.action in {"flag_possible_duplicate", "flag_outliers", "validate_column_values"}
                      or (r.action == "suggest_missing_value_action" and r.missing_strategy != "mark_as_unknown")
                      for r in applied_here)
        if after is None:
            status, why = "Resolved", ""
        elif issue.check == "exact_duplicate_rows" and applied_here:
            status, why = "Resolved", (f"All original copies removed. {after.affected_count} row(s) became identical "
                                       "only after cleaning; they were possible duplicates and are flagged, not deleted.")
        elif flagged:
            status, why = "Flagged for review", "Values kept; a flag column marks the affected rows."
        elif applied_here and after.affected_count < issue.affected_count:
            status, why = "Partly resolved", f"{after.affected_count:,} of {issue.affected_count:,} remain (unknown or ambiguous values)."
        elif any(r.decision == "rejected" for r in related):
            status, why = "Remaining", "You rejected the recommendation."
        elif related:
            status, why = "Remaining", "Recommendation not approved."
        else:
            status, why = "Remaining", "No recommendation addressed this issue."
        rows.append({"ID": issue.id, "Severity": issue.severity.title(), "Column": issue.column or "(whole rows)",
                     "Issue": issue.title, "Before": issue.affected_count,
                     "After": 0 if after is None else after.affected_count, "Status": status, "Why": why})
    report.issue_status = pd.DataFrame(rows, columns=["ID", "Severity", "Column", "Issue", "Before", "After", "Status", "Why"])
    resolved = int((report.issue_status["Status"] == "Resolved").sum()) if rows else 0
    report.checks.append(Check("Issues resolved", "pass",
                               f"{resolved} of {len(issues_before)} detected issues resolved; the rest are flagged or remain "
                               "by choice or because the correct value is unknown."))
    return report
