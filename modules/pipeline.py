"""Run the whole cleaning pipeline without the UI: used for batch processing.

read table -> profile -> detect issues -> template steps -> validate against the
data -> apply (approved = every validated step that needs no human answer) ->
validate the result -> score -> export files.

Steps that need a human decision (for example ambiguous dates without a saved
day/month order) are *not* applied in batch mode; they are reported so the
user can process that file interactively.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from modules import cleaning_engine as ce
from modules import quality_score as qs
from modules import report_generator as rg
from modules import validation_engine as ve
from modules.ai_engine import RuleBasedProvider, run_analysis
from modules.data_profiler import profile_dataset
from modules.file_handler import read_table
from modules.issue_detector import detect_issues, suggest_key_columns
from modules.recommendation_validator import ValidationResult, validate_analysis
from modules.schemas import Recommendation
from modules.templates import CleaningTemplate, to_analysis


@dataclass
class PipelineOutcome:
    file_name: str
    sheet_name: str | None = None
    ok: bool = False
    error: str = ""
    rows_before: int = 0
    rows_after: int = 0
    steps_applied: int = 0
    steps_skipped: list[tuple[str, str]] = field(default_factory=list)
    issues_detected: int = 0
    issues_remaining: int = 0
    score_before: float = 0.0
    score_after: float = 0.0
    workbook: bytes = b""
    log: pd.DataFrame = field(default_factory=pd.DataFrame)  # steps that ran
    to_review: list[Recommendation] = field(default_factory=list)  # one-step mode: changes left for a person


# One-step mode: value-changing steps run unattended only at or above this confidence.
AUTO_MIN_CONFIDENCE = 0.9
FLAG_ONLY_ACTIONS = {"flag_possible_duplicate", "flag_outliers", "validate_column_values", "suggest_missing_value_action"}


def _analyse(df: pd.DataFrame, key_columns: list[str] | None = None):
    prof = profile_dataset(df)
    keys = [k for k in key_columns or [] if k in df.columns] or suggest_key_columns(prof)
    return prof, keys, detect_issues(df, key_columns=keys, profile=prof)


def _apply_and_export(df: pd.DataFrame, validated: ValidationResult, issues: list, keys: list[str],
                      allow_row_deletion: bool, file_name: str, sheet_name: str | None,
                      approval_label: str | None = None) -> PipelineOutcome:
    """Apply the approved steps, validate, score and build the workbook."""
    out = PipelineOutcome(file_name=file_name, sheet_name=sheet_name, rows_before=len(df))
    out.steps_skipped = [(label, reason) for label, reason in validated.rejected]
    result = ce.apply_plan(df, validated.accepted, issues, allow_row_deletion=allow_row_deletion)
    if approval_label:
        result.log["Approval"] = approval_label
    out.steps_skipped += [(rid, reason) for rid, reason in result.skipped]
    report = ve.validate_cleaning(df, result, validated.accepted, issues, keys)
    before = qs.compute_quality(df, issues, keys)
    after = qs.compute_quality(result.df.reset_index(drop=True), report.issues_after, keys)
    meta = {"file_name": file_name, "sheet_name": sheet_name, "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "rows": f"{len(df):,} → {len(result.df):,}"}
    out.workbook = rg.build_workbook(df, result.df, validated.accepted, result, report, before, after, meta)
    out.log = result.log
    out.rows_after = len(result.df)
    out.steps_applied = len(result.applied_ids)
    out.issues_detected = len(issues)
    out.issues_remaining = int((report.issue_status["Status"] != "Resolved").sum())
    out.score_before, out.score_after = before.overall, after.overall
    out.ok = True
    return out


def run_template_on_table(df: pd.DataFrame, template: CleaningTemplate, file_name: str,
                          sheet_name: str | None = None) -> PipelineOutcome:
    _, keys, issues = _analyse(df, template.key_columns)
    validated = validate_analysis(to_analysis(template), df, issues, source="template", id_prefix="T")
    for rec in validated.accepted:
        rec.decision = "approved"
    return _apply_and_export(df, validated, issues, keys, template.allow_row_deletion, file_name, sheet_name)


def run_auto_on_table(df: pd.DataFrame, file_name: str, sheet_name: str | None = None,
                      date_order: str | None = None, allow_row_deletion: bool = True,
                      fix_likely: bool = False) -> PipelineOutcome:
    """Clean one table with nobody approving steps, using the offline rules only.

    Clear-cut fixes are applied and doubtful values only get a flag column. Doubtful
    *changes* (likely spelling variants, ambiguous dates) are left alone and listed in
    ``to_review``. ``date_order`` answers the ambiguous-date question up front,
    and ``fix_likely`` also applies the lower-confidence changes.
    """
    prof, keys, issues = _analyse(df)
    analysis = run_analysis(df, prof, issues, RuleBasedProvider()).analysis
    validated = validate_analysis(analysis, df, issues, source="rules")
    to_review = []
    for rec in validated.accepted:
        if rec.action == "standardize_date" and rec.needs_human_input and date_order:
            rec.date_order = date_order
            safe = True
        else:
            safe = rec.action in FLAG_ONLY_ACTIONS or (
                (fix_likely or rec.confidence >= AUTO_MIN_CONFIDENCE) and not rec.needs_human_input)
        if safe:
            rec.decision = "approved"
        else:
            to_review.append(rec)
    out = _apply_and_export(df, validated, issues, keys, allow_row_deletion, file_name, sheet_name,
                            approval_label="Automatic (one-step mode)")
    out.to_review = to_review
    return out


def run_batch(files: list[tuple[str, bytes]], template: CleaningTemplate, sheet_name: str | None = None) -> list[PipelineOutcome]:
    """Apply one template to many files. A failing file never stops the others."""
    outcomes = []
    for name, data in files:
        try:
            loaded = read_table(name, data, sheet_name if not name.lower().endswith(".csv") else None)
            outcomes.append(run_template_on_table(loaded.df, template, name, loaded.sheet_name))
        except Exception as exc:  # report and continue
            outcomes.append(PipelineOutcome(file_name=name, error=str(exc)))
    return outcomes


def summary_frame(outcomes: list[PipelineOutcome]) -> pd.DataFrame:
    return pd.DataFrame([{
        "File": o.file_name, "Sheet": o.sheet_name or "", "Status": "Cleaned" if o.ok else "Failed",
        "Rows before": o.rows_before, "Rows after": o.rows_after, "Steps applied": o.steps_applied,
        "Steps skipped": len(o.steps_skipped), "Issues found": o.issues_detected, "Issues left": o.issues_remaining,
        "Score before": o.score_before if o.ok else None, "Score after": o.score_after if o.ok else None,
        "Notes": o.error or "; ".join(f"{a}: {b}" for a, b in o.steps_skipped[:3]),
    } for o in outcomes])


def batch_zip(outcomes: list[PipelineOutcome]) -> bytes:
    """One cleaned workbook per successful file, plus batch_summary.csv."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        used = set()
        for o in outcomes:
            if not o.ok:
                continue
            stem = Path(o.file_name).stem
            name = f"{stem}_cleaned.xlsx"
            n = 2
            while name in used:
                name, n = f"{stem}_{n}_cleaned.xlsx", n + 1
            used.add(name)
            z.writestr(name, o.workbook)
        z.writestr("batch_summary.csv", rg.to_csv_bytes(summary_frame(outcomes)))
    return buf.getvalue()
