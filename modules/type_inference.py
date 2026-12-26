"""Infer what *kind* of data each column holds, without changing it.

Pandas' own dtypes are not enough for messy spreadsheets: a salary column with
"₹50,000" and "45000" is just ``object`` to pandas. Here we look at a sample of
each column's values and classify every value into one of a few kinds:

    number            45000, 45000.5, -12 (real numbers or clean numeric text)
    formatted_number  "₹50,000", "$1,200.50", "12%", "(300)"
    date              Excel dates, or text such as "2023-01-15", "15/01/2023", "Jan 5 2022"
    boolean           True/False, "yes", "no", "Y", "N"
    text              anything else

The column's inferred type is the dominant kind (>= 90% of values by default),
otherwise "mixed". Missing values are counted separately and do not vote.
Profiling and issue detection build on these results.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np
import pandas as pd

from config import settings

# Human-friendly labels for the UI.
TYPE_LABELS = {
    "number": "Number",
    "formatted_number": "Number (formatted as text)",
    "date": "Date",
    "boolean": "Boolean",
    "text": "Text",
    "mixed": "Mixed",
    "empty": "Empty",
}

_CLEAN_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
# Currency symbols / codes, thousands separators, percent, accounting negatives.
# Digit groups allow both 1,200,000 and Indian-style 12,00,000.
_FORMATTED_NUMBER = re.compile(
    r"^\(?\s*[+-]?\s*(?:[$€£¥₹]|rs\.?|inr|usd|eur|gbp)?\s*[+-]?"
    r"(?:\d{1,3}(?:[,\s]\d{2,3})+|\d+)(?:\.\d+)?"
    r"\s*(?:%|[$€£¥₹]|inr|usd|eur|gbp|k|m)?\s*\)?$",
    re.IGNORECASE,
)
_MONTHS = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_DATE_PATTERNS = [
    re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2})?)?$"),  # 2023-01-15
    re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}([ T]\d{1,2}:\d{2}(:\d{2})?)?$"),  # 15/01/2023
    re.compile(rf"^\d{{1,2}}[-\s/]?{_MONTHS}[-\s/,]*\d{{2,4}}$", re.IGNORECASE),  # 15-Jan-2023
    re.compile(rf"^{_MONTHS}[-\s/.]*\d{{1,2}}(st|nd|rd|th)?,?[-\s/]*\d{{2,4}}$", re.IGNORECASE),
]


@dataclass
class ColumnTypeInfo:
    """Result of inferring one column's type."""

    column: str
    inferred_type: str  # a key of TYPE_LABELS
    confidence: float  # share of non-missing values with the dominant kind
    kind_counts: dict[str, int]
    missing_count: int
    non_missing_count: int
    pandas_dtype: str

    @property
    def label(self) -> str:
        return TYPE_LABELS.get(self.inferred_type, self.inferred_type)


def is_missing(value: object) -> bool:
    """True for None/NaN/NaT, blank strings, and tokens like "N/A" or "null"."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in settings.MISSING_TOKENS
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def classify_value(value: object) -> str:
    """Classify a single non-missing value into one kind (see module docstring)."""
    # Native Python / NumPy types coming from Excel cells.
    if isinstance(value, (bool, np.bool_)):
        return "boolean"
    if isinstance(value, (int, float, np.integer, np.floating)):
        return "number"
    if isinstance(value, (dt.date, dt.datetime, pd.Timestamp, np.datetime64)):
        return "date"
    if not isinstance(value, str):
        return "text"

    text = value.strip()
    lowered = text.lower()
    if lowered in settings.BOOLEAN_TOKENS:
        return "boolean"
    if _CLEAN_NUMBER.match(text):
        return "number"
    if any(p.match(text) for p in _DATE_PATTERNS):
        return "date"
    if _FORMATTED_NUMBER.match(text) and any(ch.isdigit() for ch in text):
        return "formatted_number"
    return "text"


def infer_column_type(series: pd.Series, sample_size: int | None = None) -> ColumnTypeInfo:
    """Infer the type of one column from a sample of its non-missing values."""
    sample_size = sample_size or settings.TYPE_INFERENCE_SAMPLE_SIZE
    missing_mask = series.map(is_missing).astype(bool)
    present = series[~missing_mask]

    if present.empty:
        return ColumnTypeInfo(
            column=str(series.name),
            inferred_type="empty",
            confidence=1.0,
            kind_counts={},
            missing_count=int(missing_mask.sum()),
            non_missing_count=0,
            pandas_dtype=str(series.dtype),
        )

    if len(present) > sample_size:
        # A fixed random_state makes results reproducible between runs.
        present = present.sample(sample_size, random_state=42)

    counts = Counter(classify_value(v) for v in present)
    total = sum(counts.values())
    kind, top = counts.most_common(1)[0]
    share = top / total

    # Numbers and formatted numbers together still form a numeric column.
    numeric_share = (counts.get("number", 0) + counts.get("formatted_number", 0)) / total
    if share >= settings.TYPE_DOMINANCE_THRESHOLD:
        inferred = kind
    elif numeric_share >= settings.TYPE_DOMINANCE_THRESHOLD:
        inferred, share = "formatted_number", numeric_share
    else:
        inferred = "mixed"

    return ColumnTypeInfo(
        column=str(series.name),
        inferred_type=inferred,
        confidence=round(share, 3),
        kind_counts=dict(counts),
        missing_count=int(missing_mask.sum()),
        non_missing_count=int((~missing_mask).sum()),
        pandas_dtype=str(series.dtype),
    )


def infer_all_types(df: pd.DataFrame) -> list[ColumnTypeInfo]:
    """Infer the type of every column in a DataFrame."""
    return [infer_column_type(df[col]) for col in df.columns]


def types_overview(df: pd.DataFrame) -> pd.DataFrame:
    """A tidy table of column names, inferred types and sample values for the UI."""
    rows = []
    for info in infer_all_types(df):
        col = df[info.column]
        samples = [str(v) for v in col[~col.map(is_missing).astype(bool)].unique()[:3]]
        mix = ", ".join(
            f"{TYPE_LABELS[k]}: {v}" for k, v in sorted(info.kind_counts.items(), key=lambda x: -x[1])
        )
        rows.append(
            {
                "Column": info.column,
                "Inferred type": info.label,
                "Type confidence": info.confidence,
                "Non-missing": info.non_missing_count,
                "Missing": info.missing_count,
                "Value kinds (sampled)": mix or "-",
                "Example values": " | ".join(samples) or "-",
            }
        )
    return pd.DataFrame(rows)
