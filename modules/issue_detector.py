"""Automated data-quality issue detection (rules A-G).

``detect_issues(df, key_columns)`` runs every rule and returns a list of
``Issue`` objects. Each issue says *what* is wrong, *where* (column and row
numbers), *how many* cells are affected, a few examples, and which predefined
cleaning action would address it. Issues are facts plus a suggestion; nothing
is changed here, and anything uncertain is marked ``requires_review``.

Rules
-----
A  missing values            E  numeric problems (text numbers, currency, invalid, negatives, outliers)
B  duplicates (exact, key, fuzzy)  F  type inconsistencies (mixed types, Boolean styles, emails)
C  inconsistent text          G  category variants
D  dates (formats, invalid, impossible, ambiguous)

The issues feed the dashboard, the quality score and the AI prompt.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process

from config import settings
from modules import category_matching as cm
from modules.data_profiler import ColumnProfile, DatasetProfile, profile_dataset
from modules.date_analysis import analyse_dates
from modules.type_inference import classify_value, is_missing
from modules.value_parsing import to_number

# The only cleaning actions the app will ever execute (Module 5 of the spec).
ACTION_TYPES = (
    "trim_whitespace", "standardize_case", "standardize_categories", "convert_to_numeric",
    "standardize_date", "remove_exact_duplicates", "flag_possible_duplicate",
    "suggest_missing_value_action", "flag_outliers", "validate_column_values",
)

CATEGORY_LABELS = {
    "missing": "Missing values",
    "duplicate": "Duplicates",
    "text": "Inconsistent text",
    "date": "Dates",
    "numeric": "Numeric issues",
    "type": "Data-type inconsistencies",
    "category": "Category inconsistencies",
}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

_EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
_ID_NAME = re.compile(r"(^|[_\s-])(id|code|no|number|key|email|e-mail)([_\s-]|$)", re.IGNORECASE)
_DATE_NAME = re.compile(r"date|dt\b|_dt|dob|joined|joining|created|updated|time", re.IGNORECASE)
_SIGNED_NAME = re.compile(r"balance|profit|loss|change|diff|delta|variance|net|adjust|return|growth", re.IGNORECASE)


@dataclass
class Issue:
    """One detected data-quality problem."""

    id: str
    category: str  # key of CATEGORY_LABELS
    check: str  # short machine name of the rule, e.g. "leading_trailing_spaces"
    column: str | None  # None for row-level issues such as duplicate rows
    severity: str  # "high" | "medium" | "low"
    title: str
    description: str  # plain-English explanation of why it matters
    affected_count: int  # cells or rows affected
    suggested_action: str  # one of ACTION_TYPES
    requires_review: bool = True
    examples: list[str] = field(default_factory=list)
    rows: list[int] = field(default_factory=list)  # DataFrame index labels (capped)
    details: dict = field(default_factory=dict)  # rule-specific data (mappings, bounds, ...)

    def to_dict(self) -> dict:
        return asdict(self)


class _IssueList(list):
    """A list that assigns sequential ids like I001, I002 ..."""

    def add(self, **kwargs) -> None:
        kwargs["rows"] = [int(r) for r in kwargs.get("rows", [])][: settings.ISSUE_MAX_ROWS]
        kwargs["examples"] = [str(e) for e in kwargs.get("examples", [])][: settings.ISSUE_MAX_EXAMPLES]
        assert kwargs["suggested_action"] in ACTION_TYPES, kwargs["suggested_action"]
        self.append(Issue(id=f"I{len(self) + 1:03d}", **kwargs))


def _show(v: object) -> str:
    """Render a value so stray spaces are visible."""
    s = str(v)
    return repr(s) if s != s.strip() or "  " in s else s


def _text_mask(series: pd.Series) -> pd.Series:
    return series.map(lambda v: isinstance(v, str) and not is_missing(v)).astype(bool)


# ---------------------------------------------------------------------------
# A. Missing values
# ---------------------------------------------------------------------------

def _missing(df: pd.DataFrame, prof: DatasetProfile, out: _IssueList) -> None:
    for c in prof.columns:
        if c.missing_count == 0:
            continue
        col = df[c.name]
        mask = col.map(is_missing).astype(bool)
        placeholders = Counter(str(v).strip() for v in col[mask] if isinstance(v, str) and v.strip())
        blanks = int(mask.sum()) - sum(placeholders.values())
        severity = ("high" if c.missing_pct >= settings.MISSING_HIGH_PCT
                    else "medium" if c.missing_pct >= settings.MISSING_MEDIUM_PCT else "low")
        if c.non_null_count == 0:
            title, severity = f"'{c.name}' is completely empty", "medium"
        else:
            title = f"{c.missing_count:,} missing value(s) in '{c.name}' ({c.missing_pct:.1f}%)"
        parts = [f"{blanks:,} blank cell(s)"] if blanks else []
        if placeholders:
            parts.append("placeholder text " + ", ".join(f"'{k}' ×{n}" for k, n in placeholders.most_common(5)))
        out.add(
            category="missing", check="missing_values", column=c.name, severity=severity, title=title,
            description=("Missing values: " + "; ".join(parts) + ". Gaps reduce completeness and can skew totals "
                         "and averages. The right fix depends on the column (leave blank, flag, or look up the true "
                         "value); the app never fills them with zeros or guesses."),
            affected_count=c.missing_count, suggested_action="suggest_missing_value_action",
            examples=[f"row {i + 2}" for i in col[mask].index[:5]], rows=list(col[mask].index),
            details={"blank_cells": blanks, "placeholders": dict(placeholders), "missing_pct": c.missing_pct},
        )


# ---------------------------------------------------------------------------
# B. Duplicates
# ---------------------------------------------------------------------------

def suggest_key_columns(prof: DatasetProfile) -> list[str]:
    """Columns that look like identifiers: an ID-like name and mostly distinct values."""
    keys = []
    for c in prof.columns:
        ratio = c.unique_count / c.non_null_count if c.non_null_count else 0
        if _ID_NAME.search(c.name) and ratio >= 0.8:
            keys.append(c.name)
    return keys


def _normalise_row_text(df: pd.DataFrame) -> pd.Series:
    """One string per row: trimmed, lower-case, single-spaced values joined with '|'."""
    def norm(v: object) -> str:
        if is_missing(v):
            return ""
        return re.sub(r"\s+", " ", str(v).strip()).casefold()

    return df.map(norm).agg("|".join, axis=1)


def _merge_groups(pairs: list[list[int]]) -> list[list[int]]:
    """Merge overlapping groups: [[1, 2], [2, 3], [7, 8]] -> [[1, 2, 3], [7, 8]]."""
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for group in pairs:
        for other in group[1:]:
            parent[find(other)] = find(group[0])
    merged: dict[int, list[int]] = {}
    for x in parent:
        merged.setdefault(find(x), []).append(x)
    return sorted((sorted(g) for g in merged.values() if len(g) > 1), key=lambda g: g[0])


def _duplicates(df: pd.DataFrame, prof: DatasetProfile, key_columns: list[str], out: _IssueList) -> None:
    exact = df.astype(str).duplicated(keep="first")
    if exact.any():
        repeats = df[exact]
        out.add(
            category="duplicate", check="exact_duplicate_rows", column=None, severity="high",
            title=f"{int(exact.sum()):,} exact duplicate row(s)",
            description=("These rows are identical, cell for cell, to an earlier row. Duplicates inflate counts and "
                         "totals. Removing the repeats (keeping the first copy) is usually safe, but it still needs "
                         "your approval."),
            affected_count=int(exact.sum()), suggested_action="remove_exact_duplicates", requires_review=True,
            examples=[f"row {i + 2}" for i in repeats.index[:5]], rows=list(repeats.index),
        )

    for key in key_columns:
        if key not in df.columns:
            continue
        col = df[key]
        present = col[~col.map(is_missing).astype(bool)].map(str)
        # Ignore rows that are exact copies; those are reported (and fixed) by the rule above.
        present = present[~exact.loc[present.index]]
        values = sorted(set(present[present.duplicated(keep=False)]))
        if not values:
            continue
        rows = list(present[present.isin(values)].index)
        out.add(
            category="duplicate", check="duplicate_key_values", column=key, severity="high",
            title=f"{len(values):,} value(s) of key column '{key}' appear more than once",
            description=(f"'{key}' looks like an identifier, so every value should be unique. Repeated IDs on rows "
                         "that are not exact copies may be the same record entered twice with differences, or "
                         "different records sharing an ID by mistake. Review them; nothing is deleted automatically."),
            affected_count=len(rows), suggested_action="flag_possible_duplicate",
            examples=values[:8], rows=rows, details={"duplicate_values": values[:50]},
        )

    # Possible duplicates: same after normalising text, or very similar overall.
    candidates = df[~exact]
    if len(candidates) < 2:
        return
    norm = _normalise_row_text(candidates)
    groups: list[list[int]] = []
    seen: set[int] = set()
    for _, idx in norm.groupby(norm).groups.items():
        if len(idx) > 1:
            groups.append(list(idx))
            seen.update(idx)
    method = "normalised"
    if len(candidates) <= settings.FUZZY_DUPLICATE_MAX_ROWS:
        # Fuzzy similarity is only meaningful for text: "1.5" and "15.0" look alike as strings but are different
        # values. So compare the text columns, and require exact agreement on number and boolean columns.
        types = {c.name: c.inferred_type for c in prof.columns}
        text_cols = [c for c in candidates.columns if types.get(c) in ("text", "mixed")]
        exact_cols = [c for c in candidates.columns if types.get(c) in ("number", "boolean")]
        remaining_idx = candidates.index[~candidates.index.isin(seen)]
        if text_cols and len(remaining_idx) > 1:
            text = _normalise_row_text(candidates.loc[remaining_idx, text_cols])
            must_match = (candidates.loc[remaining_idx, exact_cols]
                          .map(lambda v: to_number(v) if to_number(v) is not None else str(v).strip().casefold())
                          .astype(str).agg("|".join, axis=1) if exact_cols else None)
            scores = process.cdist(text.tolist(), text.tolist(), scorer=fuzz.token_sort_ratio,
                                   score_cutoff=settings.DUPLICATE_FUZZY_THRESHOLD, workers=-1)
            ii, jj = np.nonzero(np.triu(scores, k=1))
            labels = remaining_idx.to_list()
            found = False
            for i, j in zip(ii, jj):
                if must_match is not None and must_match.iloc[i] != must_match.iloc[j]:
                    continue
                groups.append([labels[i], labels[j]])
                found = True
            if found:
                method = "normalised + fuzzy"
    groups = _merge_groups(groups)
    if groups:
        rows = sorted({r for g in groups for r in g})
        out.add(
            category="duplicate", check="possible_duplicates", column=None, severity="medium",
            title=f"{len(groups):,} group(s) of possible duplicate records",
            description=("These rows are not identical but match once capitalisation and spacing are ignored, or are "
                         f"at least {settings.DUPLICATE_FUZZY_THRESHOLD}% similar overall. They may be the same record "
                         "entered twice. They are only flagged: deciding which copy to keep needs a human."),
            affected_count=len(rows), suggested_action="flag_possible_duplicate",
            examples=[" ≈ ".join(f"row {r + 2}" for r in g) for g in groups[:8]], rows=rows,
            details={"groups": [[int(r) for r in g] for g in groups[:200]], "method": method,
                     "fuzzy_skipped": len(candidates) > settings.FUZZY_DUPLICATE_MAX_ROWS},
        )


# ---------------------------------------------------------------------------
# C. Inconsistent text
# ---------------------------------------------------------------------------

def _case_style(s: str) -> str | None:
    letters = [ch for ch in s if ch.isalpha()]
    if len(letters) < 2:
        return None
    if s.isupper():
        return "UPPER"
    if s.islower():
        return "lower"
    if s.strip() == s.strip().title():
        return "Title"
    return "Other"


def _text(df: pd.DataFrame, prof: DatasetProfile, out: _IssueList) -> None:
    for c in prof.columns:
        col = df[c.name]
        texts = col[_text_mask(col)]
        if texts.empty:
            continue
        padded = texts[texts != texts.str.strip()]
        if len(padded):
            out.add(
                category="text", check="leading_trailing_spaces", column=c.name, severity="low",
                title=f"{len(padded):,} value(s) in '{c.name}' have leading or trailing spaces",
                description=("Invisible spaces make 'Pune ' and 'Pune' count as different values in filters, "
                             "pivots and lookups. Trimming them is safe and does not change meaning."),
                affected_count=len(padded), suggested_action="trim_whitespace", requires_review=False,
                examples=[_show(v) for v in padded.unique()], rows=list(padded.index),
            )
        multi = texts[texts.str.strip().str.contains(r"\s{2,}", regex=True)]
        if len(multi):
            out.add(
                category="text", check="repeated_spaces", column=c.name, severity="low",
                title=f"{len(multi):,} value(s) in '{c.name}' contain repeated spaces",
                description="Double spaces inside text ('Asha  Rao') break matching. Collapsing them to one space is safe.",
                affected_count=len(multi), suggested_action="trim_whitespace", requires_review=False,
                examples=[_show(v) for v in multi.unique()], rows=list(multi.index),
            )
        # Inconsistent capitalisation in free-text columns (categories are handled by rule G).
        if c.inferred_type == "text" and not c.is_categorical and len(texts) >= 5:
            styles = texts.map(_case_style).dropna()
            if len(styles) >= 5:
                counts = styles.value_counts()
                dominant, share = counts.index[0], counts.iloc[0] / len(styles)
                odd = styles[styles != dominant]
                odd = odd[odd != "Other"] if dominant != "Other" else odd
                if dominant in {"Title", "UPPER", "lower"} and share >= 0.6 and len(odd):
                    out.add(
                        category="text", check="inconsistent_capitalisation", column=c.name, severity="low",
                        title=f"{len(odd):,} value(s) in '{c.name}' break the column's usual {dominant} case",
                        description=(f"Most values are written in {dominant} case ({share:.0%}), but some are not. "
                                     "Consistent capitalisation makes reports look professional and matching reliable."),
                        affected_count=len(odd), suggested_action="standardize_case", requires_review=True,
                        examples=[_show(texts[i]) for i in odd.index[:8]], rows=list(odd.index),
                        details={"dominant_case": dominant, "case_counts": counts.to_dict()},
                    )


# ---------------------------------------------------------------------------
# D. Dates
# ---------------------------------------------------------------------------

def _is_date_column(c: ColumnProfile, series: pd.Series) -> bool:
    if c.inferred_type == "date":
        return True
    if c.non_null_count == 0:
        return False
    if _DATE_NAME.search(c.name) and c.inferred_type in {"mixed", "text"}:
        sample = series[~series.map(is_missing).astype(bool)].head(500)
        kinds = Counter(classify_value(v) for v in sample)
        return kinds.get("date", 0) / max(1, len(sample)) >= 0.5
    if c.inferred_type == "mixed":
        sample = series[~series.map(is_missing).astype(bool)].head(500)
        kinds = Counter(classify_value(v) for v in sample)
        return kinds.get("date", 0) / max(1, len(sample)) >= 0.6
    return False


def _date_example(series: pd.Series, a, pattern: str) -> str:
    """First valid value written in ``pattern`` (any value if none is valid), shown readably."""
    rows = [i for i, v in a.values.items() if v.pattern == pattern]
    valid = [i for i in rows if a.values[i].status == "valid"] or rows
    raw = series[valid[0]]
    shown = f"{pd.Timestamp(raw):%Y-%m-%d} (Excel date)" if pattern == "Excel date" else _show(raw)
    return f"{pattern}: {shown}" if pattern != "Excel date" else shown


def _dates(df: pd.DataFrame, prof: DatasetProfile, out: _IssueList) -> None:
    for c in prof.columns:
        series = df[c.name]
        if not _is_date_column(c, series):
            continue
        a = analyse_dates(series)
        patterns = a.date_patterns
        if len(patterns) > 1:
            out.add(
                category="date", check="mixed_date_formats", column=c.name, severity="medium",
                title=f"'{c.name}' mixes {len(patterns)} date formats",
                description=("Dates are written in several styles (" + ", ".join(
                    f"{p} ×{a.pattern_counts[p]}" for p in patterns[:6]) + "). Mixed formats are often read "
                    "incorrectly by Excel and other tools. They can be converted to one format once the ambiguous "
                    "ones are confirmed."),
                affected_count=sum(a.pattern_counts[p] for p in patterns[1:]),
                suggested_action="standardize_date", requires_review=True,
                examples=[_date_example(series, a, p) for p in patterns],
                details={"pattern_counts": a.pattern_counts, "order_by_pattern": a.order_by_pattern},
            )
        invalid = a.rows_with("invalid")
        if invalid:
            out.add(
                category="date", check="invalid_dates", column=c.name, severity="high",
                title=f"{len(invalid):,} invalid date(s) in '{c.name}'",
                description=("These values cannot be read as real dates (for example 31 February, month 13, or "
                             "text such as 'not available'). The correct date is unknown, so they need a person "
                             "to look them up or mark them as missing."),
                affected_count=len(invalid), suggested_action="validate_column_values", requires_review=True,
                examples=[f"{_show(series[i])} ({a.values[i].reason})" for i in invalid], rows=invalid,
            )
        out_of_range = a.rows_with("out_of_range")
        if out_of_range:
            out.add(
                category="date", check="impossible_dates", column=c.name, severity="high",
                title=f"{len(out_of_range):,} implausible date(s) in '{c.name}'",
                description=(f"These dates fall outside {settings.DATE_MIN_YEAR}-{settings.DATE_MAX_YEAR}, which is "
                             "almost always a typing error."),
                affected_count=len(out_of_range), suggested_action="validate_column_values",
                examples=[_show(series[i]) for i in out_of_range], rows=out_of_range,
            )
        ambiguous = a.rows_with("ambiguous")
        if ambiguous:
            out.add(
                category="date", check="ambiguous_dates", column=c.name, severity="high",
                title=f"{len(ambiguous):,} ambiguous date(s) in '{c.name}'",
                description=("Dates like 05/04/2023 could mean 5 April or 4 May, and nothing else in the column "
                             "settles which. The app will not guess: you choose day-first or month-first for these "
                             "patterns before any conversion."),
                affected_count=len(ambiguous), suggested_action="standardize_date", requires_review=True,
                examples=[f"{_show(series[i])} ({a.values[i].reason})" for i in ambiguous], rows=ambiguous,
                details={"order_by_pattern": a.order_by_pattern},
            )
        conflicts = [p for p, o in a.order_by_pattern.items() if o == "conflict"]
        if conflicts:
            out.add(
                category="date", check="conflicting_date_order", column=c.name, severity="high",
                title=f"'{c.name}' uses both day-first and month-first dates in the same format",
                description=(f"Within pattern(s) {', '.join(conflicts)} some values only make sense day-first and "
                             "others only month-first. Data from different sources was probably combined; these "
                             "need manual review."),
                affected_count=sum(1 for v in a.values.values() if v.pattern in conflicts),
                suggested_action="validate_column_values",
                rows=[i for i, v in a.values.items() if v.pattern in conflicts],
            )


# ---------------------------------------------------------------------------
# E. Numeric issues
# ---------------------------------------------------------------------------

def _fmt_number(x: float) -> str:
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}"


def _numeric(df: pd.DataFrame, prof: DatasetProfile, out: _IssueList) -> None:
    for c in prof.columns:
        if c.numeric_parsed is None:  # profiler decided the column is not numeric
            continue
        col = df[c.name]
        present = col[~col.map(is_missing).astype(bool)]
        native = present.map(lambda v: isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool))
        texts = present[~native.astype(bool)].map(str)
        parsed = present.map(to_number)

        # Clean numbers stored as text, only meaningful when the column also has real numbers (Excel).
        if native.any():
            text_numbers = texts[texts.map(lambda s: classify_value(s) == "number")]
            if len(text_numbers):
                out.add(
                    category="numeric", check="numbers_stored_as_text", column=c.name, severity="medium",
                    title=f"{len(text_numbers):,} number(s) stored as text in '{c.name}'",
                    description=("Excel treats these cells as text, so they are skipped by SUM, AVERAGE and charts. "
                                 "Converting them to real numbers does not change their value."),
                    affected_count=len(text_numbers), suggested_action="convert_to_numeric", requires_review=False,
                    examples=list(text_numbers.unique()), rows=list(text_numbers.index),
                )

        formatted = texts[texts.map(lambda s: classify_value(s) == "formatted_number") & parsed.loc[texts.index].notna()]
        if len(formatted):
            symbols = sorted({ch for s in formatted for ch in s if ch in "$€£¥₹%,()"}
                             | ({"Rs"} if formatted.str.contains(r"(?i)\brs\b").any() else set()))
            out.add(
                category="numeric", check="formatted_numbers", column=c.name, severity="medium",
                title=f"{len(formatted):,} value(s) in '{c.name}' contain currency symbols or separators",
                description=("Values like '₹50,000' are text, not numbers, so they cannot be summed or compared. "
                             "Each can be converted exactly (₹50,000 → 50000). If the column mixes currencies, "
                             "check that before converting. Symbols found: " + " ".join(symbols) + "."),
                affected_count=len(formatted), suggested_action="convert_to_numeric", requires_review=True,
                examples=[f"{s} → {_fmt_number(to_number(s))}" for s in formatted.unique()], rows=list(formatted.index),
                details={"symbols": symbols},
            )

        invalid = present[parsed.isna()]
        if len(invalid):
            out.add(
                category="numeric", check="invalid_numbers", column=c.name, severity="high",
                title=f"{len(invalid):,} non-numeric value(s) in numeric column '{c.name}'",
                description=("These entries cannot be converted to a number unambiguously (for example 'TBD', "
                             "'ten' or '2.5 lakh'). The app will not guess a value; decide whether to correct each "
                             "one, mark it missing, or keep it as is."),
                affected_count=len(invalid), suggested_action="validate_column_values", requires_review=True,
                examples=[_show(v) for v in invalid.unique()], rows=list(invalid.index),
            )

        numbers = pd.to_numeric(parsed, errors="coerce").dropna()
        if numbers.empty:
            continue
        negatives = numbers[numbers < 0]
        if len(negatives) and len(negatives) / len(numbers) <= 0.1 and not _SIGNED_NAME.search(c.name):
            out.add(
                category="numeric", check="unexpected_negatives", column=c.name, severity="medium",
                title=f"{len(negatives):,} unexpected negative value(s) in '{c.name}'",
                description=("Almost every value in this column is positive, so these negatives may be data-entry "
                             "errors (a stray minus sign) or genuine refunds/adjustments. Check them; they are only flagged."),
                affected_count=len(negatives), suggested_action="flag_outliers", requires_review=True,
                examples=[_show(present[i]) for i in negatives.index], rows=list(negatives.index),
            )
        # Columns with only a handful of distinct values (price lists, ratings) are discrete:
        # Tukey fences would flag legitimate values, so they are skipped.
        if len(numbers) >= settings.OUTLIER_MIN_VALUES and numbers.nunique() > 10:
            q1, q3 = numbers.quantile([0.25, 0.75])
            iqr = q3 - q1
            k = settings.OUTLIER_IQR_MULTIPLIER
            low, high = q1 - k * iqr, q3 + k * iqr
            outliers = numbers[(numbers < low) | (numbers > high)]
            if iqr > 0 and len(outliers):
                out.add(
                    category="numeric", check="outliers", column=c.name, severity="medium",
                    title=f"{len(outliers):,} extreme value(s) in '{c.name}'",
                    description=(f"These values lie far outside the typical range (below {low:,.2f} or above "
                                 f"{high:,.2f}, using Q1/Q3 ± {k:g}×IQR). They may be typos such as extra zeros, or "
                                 "real but unusual cases. Outliers are flagged, never removed automatically."),
                    affected_count=len(outliers), suggested_action="flag_outliers", requires_review=True,
                    examples=[_show(present[i]) for i in outliers.sort_values().index], rows=list(outliers.index),
                    details={"lower_bound": float(low), "upper_bound": float(high), "q1": float(q1), "q3": float(q3)},
                )


# ---------------------------------------------------------------------------
# F. Data-type inconsistencies
# ---------------------------------------------------------------------------

_BOOL_TRUE = {"true", "yes", "y", "t", "1"}
_BOOL_FALSE = {"false", "no", "n", "f", "0"}
_BOOL_PAIRS = {"yes/no": ("Yes", "No"), "true/false": ("TRUE", "FALSE"), "y/n": ("Y", "N"), "1/0": ("1", "0")}


def _types(df: pd.DataFrame, prof: DatasetProfile, out: _IssueList) -> None:
    from modules.type_inference import TYPE_LABELS, infer_column_type

    for c in prof.columns:
        col = df[c.name]
        present = col[~col.map(is_missing).astype(bool)]
        if present.empty:
            continue
        info = infer_column_type(col)

        # Mixed kinds (numbers + text, dates + text, ...). Numeric/date columns already get detailed issues.
        if c.inferred_type == "mixed" and c.numeric_parsed is None and not _is_date_column(c, col):
            kinds = Counter(classify_value(v) for v in present)
            top = ", ".join(f"{TYPE_LABELS[k]} ×{n}" for k, n in kinds.most_common())
            minority = [k for k, _ in kinds.most_common()[1:]]
            rows = [i for i, v in present.items() if classify_value(v) in minority]
            out.add(
                category="type", check="mixed_types", column=c.name, severity="medium",
                title=f"'{c.name}' mixes different kinds of values",
                description=(f"Values found: {top}. A column should hold one kind of value; the minority values may "
                             "be errors or may belong in a different column."),
                affected_count=len(rows), suggested_action="validate_column_values",
                examples=[_show(present[i]) for i in rows[:8]], rows=rows, details={"kind_counts": dict(kinds)},
            )

        # Inconsistent Boolean representations: Yes / Y / TRUE / true ...
        kinds = info.kind_counts
        if kinds.get("boolean", 0) / max(1, sum(kinds.values())) >= 0.8:
            reps = Counter(str(v).strip() for v in present)
            truthy = sorted(r for r in reps if r.lower() in _BOOL_TRUE)
            falsy = sorted(r for r in reps if r.lower() in _BOOL_FALSE)
            if len(truthy) > 1 or len(falsy) > 1:
                # Map everything onto the single most-used style, so the pair stays consistent.
                style_of = {"true": "true/false", "false": "true/false", "t": "true/false", "f": "true/false",
                            "yes": "yes/no", "no": "yes/no", "y": "y/n", "n": "y/n", "1": "1/0", "0": "1/0"}
                style_rows = Counter()
                for r, n in reps.items():
                    style_rows[style_of.get(r.lower(), "other")] += n
                style = style_rows.most_common(1)[0][0]
                canonical_true, canonical_false = _BOOL_PAIRS[style]
                mapping = {r: canonical_true for r in truthy if r != canonical_true}
                mapping |= {r: canonical_false for r in falsy if r != canonical_false}
                affected = sum(reps[r] for r in mapping)
                out.add(
                    category="type", check="inconsistent_booleans", column=c.name, severity="low",
                    title=f"'{c.name}' writes yes/no values in {len(truthy) + len(falsy)} different ways",
                    description=("True values appear as " + ", ".join(truthy) + " and false values as " +
                                 ", ".join(falsy) + ". One consistent pair makes filtering and counting reliable."),
                    affected_count=affected, suggested_action="standardize_categories", requires_review=True,
                    examples=[f"{k} → {v}" for k, v in mapping.items()],
                    rows=[i for i, v in present.items() if str(v).strip() in mapping],
                    details={"mapping": mapping, "confidence": 0.95},
                )

        # Email format check.
        texts = present.map(str).str.strip()
        looks_email = "email" in c.name.lower() or "e-mail" in c.name.lower() or texts.str.contains("@").mean() >= 0.5
        if looks_email and c.inferred_type in {"text", "mixed"}:
            bad = texts[~texts.map(lambda s: bool(_EMAIL.match(s)))]
            if len(bad):
                out.add(
                    category="type", check="invalid_emails", column=c.name, severity="medium",
                    title=f"{len(bad):,} invalid email address(es) in '{c.name}'",
                    description=("These values do not look like a valid email (missing '@', missing domain, double "
                                 "'@'...). The correct address is unknown, so they are flagged for review."),
                    affected_count=len(bad), suggested_action="validate_column_values", requires_review=True,
                    examples=[_show(present[i]) for i in bad.index], rows=list(bad.index),
                )


# ---------------------------------------------------------------------------
# G. Category inconsistencies
# ---------------------------------------------------------------------------

def _categories(df: pd.DataFrame, prof: DatasetProfile, out: _IssueList) -> None:
    for c in prof.columns:
        if c.inferred_type not in {"text", "mixed"} or c.non_null_count == 0:
            continue
        if not (2 <= c.unique_count <= settings.CATEGORY_MAX_DISTINCT and c.unique_count <= 0.5 * c.non_null_count):
            continue
        col = df[c.name]
        texts = col[_text_mask(col)]
        groups = cm.find_category_groups(texts.value_counts().to_dict())
        if not groups:
            continue
        mapping, confidences, methods = {}, {}, {}
        for g in groups:
            for variant, canonical in g.mapping.items():
                mapping[variant] = canonical
                confidences[variant] = g.confidence_of(variant)
                methods[variant] = g.member_methods.get(variant, g.method)
        affected = int(texts.isin(list(mapping)).sum())
        min_conf = min(confidences.values())
        out.add(
            category="category", check="category_variants", column=c.name,
            severity="medium" if affected / max(1, c.non_null_count) >= 0.05 else "low",
            title=f"{len(groups):,} group(s) of equivalent categories in '{c.name}'",
            description=("Some values appear to name the same category in different ways, which splits counts in "
                         "pivots and charts. Each variant below is mapped to the most common spelling. Spacing/case "
                         "matches are near-certain; spelling and abbreviation matches need your judgement. Other "
                         "synonyms (e.g. 'HR' = 'Human Resources') are left for the AI step."),
            affected_count=affected, suggested_action="standardize_categories", requires_review=True,
            examples=[" · ".join(_show(m) for m in g.members) + f" → {g.canonical}" for g in groups],
            rows=list(texts[texts.isin(list(mapping))].index),
            details={
                "mapping": mapping,
                "confidence": confidences,
                "method": methods,
                "min_confidence": min_conf,
                "groups": [{"canonical": g.canonical, "members": g.members, "support": g.support} for g in groups],
            },
        )


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def detect_issues(df: pd.DataFrame, key_columns: list[str] | None = None,
                  profile: DatasetProfile | None = None) -> list[Issue]:
    """Run every rule. ``key_columns`` defaults to ``suggest_key_columns``."""
    prof = profile or profile_dataset(df)
    keys = suggest_key_columns(prof) if key_columns is None else key_columns
    out = _IssueList()
    _missing(df, prof, out)
    _duplicates(df, prof, keys, out)
    _text(df, prof, out)
    _dates(df, prof, out)
    _numeric(df, prof, out)
    _types(df, prof, out)
    _categories(df, prof, out)
    out.sort(key=lambda i: (SEVERITY_ORDER[i.severity], list(CATEGORY_LABELS).index(i.category), -i.affected_count))
    for n, issue in enumerate(out, start=1):
        issue.id = f"I{n:03d}"
    return list(out)


def issues_table(issues: list[Issue]) -> pd.DataFrame:
    """One row per issue, for tables and charts."""
    return pd.DataFrame([{
        "ID": i.id,
        "Severity": i.severity.title(),
        "Category": CATEGORY_LABELS[i.category],
        "Column": i.column or "(whole rows)",
        "Issue": i.title,
        "Affected": i.affected_count,
        "Suggested action": i.suggested_action,
        "Needs review": "Yes" if i.requires_review else "No",
    } for i in issues], columns=["ID", "Severity", "Category", "Column", "Issue", "Affected",
                                  "Suggested action", "Needs review"])
