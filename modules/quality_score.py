"""A transparent, configurable data-quality score (0-100).

Each dimension is the share of cells (or rows) that pass its checks:

* **Completeness**: cells that are not missing (blank, 'N/A', 'null', ...).
* **Uniqueness**: rows that are not exact duplicates, and key-column values
  that are not repeated.
* **Validity**: non-missing cells with no format problem (invalid dates,
  text in number columns, invalid emails, currency text, mixed types).
* **Consistency**: non-missing cells with no inconsistency (stray spaces,
  capitalisation, category variants, Boolean styles, mixed date formats).
* **Accuracy**: only where a rule exists to judge it. Here: plausibility of
  numeric columns (no unexpected negatives or extreme outliers). True accuracy
  needs a trusted reference, which a spreadsheet alone does not have.

The overall score is a weighted average (weights in ``config/settings.py``),
re-normalised over the dimensions that apply. A score is an *indicator* of
how tidy and internally consistent data is, not proof that it is correct.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from config import settings
from modules.issue_detector import Issue
from modules.type_inference import is_missing

VALIDITY_CHECKS = {"invalid_dates", "impossible_dates", "conflicting_date_order", "invalid_numbers",
                   "invalid_emails", "mixed_types", "formatted_numbers", "numbers_stored_as_text"}
CONSISTENCY_CHECKS = {"leading_trailing_spaces", "repeated_spaces", "inconsistent_capitalisation",
                      "category_variants", "inconsistent_booleans", "mixed_date_formats", "ambiguous_dates"}
ACCURACY_CHECKS = {"unexpected_negatives", "outliers"}
DISCLAIMER = ("The quality score measures completeness, uniqueness, format validity, consistency and rule-based "
              "plausibility. It is an indicator, not proof that the data is factually accurate: a well-formed "
              "salary can still be the wrong salary.")


@dataclass
class QualityScore:
    overall: float
    dimensions: dict[str, float | None]  # None = not applicable
    weights: dict[str, float]
    per_column: pd.DataFrame
    details: dict[str, str] = field(default_factory=dict)


def _pct(bad: int, total: int) -> float | None:
    return None if total <= 0 else round(100 * (1 - bad / total), 1)


def compute_quality(df: pd.DataFrame, issues: list[Issue], key_columns: list[str] | None = None) -> QualityScore:
    """Score ``df`` using issues detected on the same ``df`` (same row labels)."""
    columns = [c for c in df.columns if not str(c).startswith("Flag: ")]
    n_rows = len(df)
    missing = df[columns].map(is_missing) if columns else pd.DataFrame()
    non_missing = {c: int((~missing[c]).sum()) for c in columns}

    def bad_cells(checks: set[str]) -> dict[str, set]:
        out: dict[str, set] = {c: set() for c in columns}
        for i in issues:
            if i.check in checks and i.column in out:
                out[i.column].update(i.rows)
        return out

    validity_bad, consistency_bad, accuracy_bad = (bad_cells(VALIDITY_CHECKS), bad_cells(CONSISTENCY_CHECKS),
                                                   bad_cells(ACCURACY_CHECKS))
    numeric_cols = {i.column for i in issues if i.check in ACCURACY_CHECKS} | {
        c for c in columns if pd.to_numeric(df[c], errors="coerce").notna().mean() >= 0.5}

    rows = []
    for c in columns:
        nm = non_missing[c]
        rows.append({
            "Column": c,
            "Completeness": _pct(int(missing[c].sum()), n_rows),
            "Validity": _pct(len(validity_bad[c]), nm),
            "Consistency": _pct(len(consistency_bad[c]), nm),
            "Accuracy": _pct(len(accuracy_bad[c]), nm) if c in numeric_cols else None,
        })
    per_column = pd.DataFrame(rows, columns=["Column", "Completeness", "Validity", "Consistency", "Accuracy"])
    per_column["Column score"] = per_column[["Completeness", "Validity", "Consistency", "Accuracy"]].mean(axis=1, skipna=True).round(1)

    total_cells = n_rows * len(columns)
    total_non_missing = sum(non_missing.values())
    dup_rows = int(df[columns].astype(str).duplicated().sum()) if columns else 0
    key_total = key_dups = 0
    for k in key_columns or []:
        if k in df.columns:
            present = df[k][~df[k].map(is_missing).astype(bool)].map(str)
            key_total += len(present)
            key_dups += int(present.duplicated(keep="first").sum())
    uniq_parts = [p for p in (_pct(dup_rows, n_rows), _pct(key_dups, key_total)) if p is not None]
    accuracy_total = sum(non_missing[c] for c in numeric_cols if c in non_missing)

    dims = {
        "Completeness": _pct(int(missing.values.sum()) if columns else 0, total_cells),
        "Uniqueness": round(sum(uniq_parts) / len(uniq_parts), 1) if uniq_parts else None,
        "Validity": _pct(sum(len(v) for v in validity_bad.values()), total_non_missing),
        "Consistency": _pct(sum(len(v) for v in consistency_bad.values()), total_non_missing),
        "Accuracy": _pct(sum(len(accuracy_bad[c]) for c in numeric_cols if c in accuracy_bad), accuracy_total)
        if numeric_cols else None,
    }
    weights = {k: w for k, w in settings.QUALITY_WEIGHTS.items() if dims.get(k) is not None and w > 0}
    total_w = sum(weights.values())
    overall = round(sum(dims[k] * w for k, w in weights.items()) / total_w, 1) if total_w else 0.0

    details = {
        "Completeness": f"{int(missing.values.sum()) if columns else 0:,} of {total_cells:,} cells missing.",
        "Uniqueness": f"{dup_rows:,} exact duplicate row(s)" + (f"; {key_dups:,} repeated key value(s)." if key_total else "."),
        "Validity": f"{sum(len(v) for v in validity_bad.values()):,} cell(s) with format problems.",
        "Consistency": f"{sum(len(v) for v in consistency_bad.values()):,} cell(s) written inconsistently.",
        "Accuracy": (f"{sum(len(accuracy_bad[c]) for c in numeric_cols if c in accuracy_bad):,} implausible numeric value(s)."
                     if numeric_cols else "Not applicable: no numeric columns to check."),
    }
    return QualityScore(overall=overall, dimensions=dims, weights={k: round(w / total_w, 3) for k, w in weights.items()},
                        per_column=per_column, details=details)


MEASURES = {
    "Completeness": "Share of cells that are not missing.",
    "Uniqueness": "Rows that are not exact duplicates, and key values that are not repeated.",
    "Validity": "Non-missing cells without format problems.",
    "Consistency": "Non-missing cells written consistently.",
    "Accuracy": "Numeric values that pass plausibility rules (no unexpected negatives or extreme outliers).",
}


def comparison_table(before: QualityScore, after: QualityScore | None) -> pd.DataFrame:
    """One row per dimension (plus Overall) with before/after scores and what was counted."""
    rows = [{"Dimension": "Overall", "Weight": None, "Before": before.overall,
             "After": after.overall if after else None,
             "What it measures": "Weighted average of the dimensions below.", "Before detail": "", "After detail": ""}]
    for dim in settings.QUALITY_WEIGHTS:
        rows.append({"Dimension": dim, "Weight": before.weights.get(dim), "Before": before.dimensions.get(dim),
                     "After": after.dimensions.get(dim) if after else None, "What it measures": MEASURES[dim],
                     "Before detail": before.details.get(dim, ""),
                     "After detail": after.details.get(dim, "") if after else ""})
    out = pd.DataFrame(rows)
    out.insert(4, "Change", (out["After"] - out["Before"]).round(1) if after else None)
    if after is None:
        out = out.drop(columns=["After", "Change", "After detail"])
    return out
