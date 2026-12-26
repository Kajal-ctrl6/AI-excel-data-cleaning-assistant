"""Data profiling: measure every column and the dataset as a whole.

Profiling describes the data; it does not judge it. It answers "how many
blanks, how many distinct values, what is the range?" The issue
detector turns these facts (plus its own rules) into issues.

Main entry point: ``profile_dataset(df) -> DatasetProfile``.
Nothing here modifies the DataFrame.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

import pandas as pd

from modules.type_inference import ColumnTypeInfo, infer_column_type, is_missing
from modules.value_parsing import to_number

TOP_N = 10
NUMERIC_TYPES = {"number", "formatted_number"}
CATEGORY_MAX_DISTINCT = 50  # a text column with at most this many distinct values is "categorical"
_MULTI_SPACE = re.compile(r"\s{2,}")


@dataclass
class ColumnProfile:
    """Everything we measure about one column."""

    name: str
    inferred_type: str
    type_label: str
    type_confidence: float
    pandas_dtype: str
    row_count: int
    non_null_count: int
    missing_count: int
    missing_pct: float
    unique_count: int  # distinct non-missing values, compared exactly as stored
    duplicate_count: int  # non-missing values that repeat an earlier value
    is_unique: bool  # every non-missing value is different (candidate ID column)
    is_categorical: bool
    top_values: list[tuple[str, int]] = field(default_factory=list)
    # Numeric statistics (only for numeric columns, from values that parse cleanly)
    numeric_parsed: int | None = None
    numeric_unparsed: int | None = None
    min: float | None = None
    max: float | None = None
    mean: float | None = None
    median: float | None = None
    std: float | None = None
    negative_count: int | None = None
    # Formatting hints (text values only)
    leading_trailing_space: int = 0
    multiple_spaces: int = 0
    case_variant_groups: int = 0  # groups like {"Pune", "PUNE", "pune "}
    case_variant_examples: list[list[str]] = field(default_factory=list)

    @property
    def formatting_issue_count(self) -> int:
        return self.leading_trailing_space + self.multiple_spaces + self.case_variant_groups

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DatasetProfile:
    """Dataset-level summary plus one ``ColumnProfile`` per column."""

    row_count: int
    column_count: int
    total_cells: int
    missing_cells: int
    exact_duplicate_rows: int  # rows identical to an earlier row
    empty_columns: list[str]
    columns: list[ColumnProfile]

    @property
    def missing_pct(self) -> float:
        return self.missing_cells / self.total_cells * 100 if self.total_cells else 0.0

    def column(self, name: str) -> ColumnProfile:
        return next(c for c in self.columns if c.name == name)

    def to_frame(self) -> pd.DataFrame:
        """One row per column, ready to show in a table."""
        return pd.DataFrame([c.to_dict() for c in self.columns])


# ---------------------------------------------------------------------------
# Column profiling
# ---------------------------------------------------------------------------

def _as_text(value: object) -> str:
    return value if isinstance(value, str) else str(value)


def _formatting_hints(present: pd.Series) -> tuple[int, int, int, list[list[str]]]:
    """Count whitespace problems and groups of values that differ only by case/spacing."""
    texts = present[present.map(lambda v: isinstance(v, str))]
    if texts.empty:
        return 0, 0, 0, []
    padded = int((texts != texts.str.strip()).sum())
    multi = int(texts.map(lambda s: bool(_MULTI_SPACE.search(s.strip()))).sum())

    distinct = pd.Series(texts.unique())
    keys = distinct.map(lambda s: _MULTI_SPACE.sub(" ", s.strip()).casefold())
    groups = distinct.groupby(keys).agg(list)
    variant_groups = groups[groups.map(len) > 1]
    examples = [sorted(g)[:4] for g in variant_groups.head(5)]
    return padded, multi, int(len(variant_groups)), examples


def _is_mostly_numeric(info: ColumnTypeInfo) -> bool:
    """Numeric columns, and mixed columns where at least half the values are numbers.

    A "mixed" salary column with some 'TBD' entries still deserves min/max/mean,
    computed from the values that convert cleanly.
    """
    if info.inferred_type in NUMERIC_TYPES:
        return True
    total = sum(info.kind_counts.values())
    numeric = info.kind_counts.get("number", 0) + info.kind_counts.get("formatted_number", 0)
    return info.inferred_type == "mixed" and total > 0 and numeric / total >= 0.5


def profile_column(series: pd.Series, type_info: ColumnTypeInfo | None = None) -> ColumnProfile:
    """Profile one column. ``type_info`` can be passed in to avoid recomputing it."""
    info = type_info or infer_column_type(series)
    row_count = len(series)
    missing_mask = series.map(is_missing).astype(bool)
    present = series[~missing_mask]
    non_null = int(len(present))

    # Compare values as text so that 1 (int) and "1" from mixed Excel cells count once.
    as_text = present.map(_as_text)
    value_counts = as_text.value_counts()
    unique_count = int(len(value_counts))
    top_values = [(str(v), int(c)) for v, c in value_counts.head(TOP_N).items()]

    profile = ColumnProfile(
        name=str(series.name),
        inferred_type=info.inferred_type,
        type_label=info.label,
        type_confidence=info.confidence,
        pandas_dtype=str(series.dtype),
        row_count=row_count,
        non_null_count=non_null,
        missing_count=int(missing_mask.sum()),
        missing_pct=round(missing_mask.mean() * 100, 2) if row_count else 0.0,
        unique_count=unique_count,
        duplicate_count=non_null - unique_count,
        is_unique=non_null > 0 and unique_count == non_null,
        is_categorical=info.inferred_type in {"text", "boolean", "mixed"}
        and 0 < unique_count <= CATEGORY_MAX_DISTINCT
        and unique_count < non_null,
        top_values=top_values,
    )

    if _is_mostly_numeric(info):
        numbers = pd.to_numeric(present.map(to_number), errors="coerce")
        parsed = numbers.dropna()
        profile.numeric_parsed = int(len(parsed))
        profile.numeric_unparsed = non_null - int(len(parsed))
        if not parsed.empty:
            profile.min = float(parsed.min())
            profile.max = float(parsed.max())
            profile.mean = float(parsed.mean())
            profile.median = float(parsed.median())
            profile.std = float(parsed.std()) if len(parsed) > 1 else 0.0
            profile.negative_count = int((parsed < 0).sum())

    (
        profile.leading_trailing_space,
        profile.multiple_spaces,
        profile.case_variant_groups,
        profile.case_variant_examples,
    ) = _formatting_hints(present)
    return profile


# ---------------------------------------------------------------------------
# Dataset profiling
# ---------------------------------------------------------------------------

def count_exact_duplicate_rows(df: pd.DataFrame) -> int:
    """Rows that are identical, cell for cell, to an earlier row.

    Values are compared as text so mixed-type Excel columns compare reliably.
    The first occurrence is not counted; only the repeats.
    """
    if df.empty:
        return 0
    normalised = df.astype(str)
    return int(normalised.duplicated(keep="first").sum())


def profile_dataset(df: pd.DataFrame) -> DatasetProfile:
    """Profile every column and compute dataset-level totals."""
    columns = [profile_column(df[col]) for col in df.columns]
    missing_cells = sum(c.missing_count for c in columns)
    return DatasetProfile(
        row_count=len(df),
        column_count=df.shape[1],
        total_cells=len(df) * df.shape[1],
        missing_cells=missing_cells,
        exact_duplicate_rows=count_exact_duplicate_rows(df),
        empty_columns=[c.name for c in columns if c.non_null_count == 0],
        columns=columns,
    )


def summary_table(profile: DatasetProfile) -> pd.DataFrame:
    """A compact, human-readable profile table (one row per column) for the UI."""
    def fmt(x: float | None) -> float | None:
        return None if x is None else round(x, 2)

    rows = []
    for c in profile.columns:
        rows.append({
            "Column": c.name,
            "Type": c.type_label,
            "Non-missing": c.non_null_count,
            "Missing": c.missing_count,
            "Missing %": c.missing_pct / 100,
            "Unique": c.unique_count,
            "Repeated values": c.duplicate_count,
            "Min": fmt(c.min),
            "Median": fmt(c.median),
            "Mean": fmt(c.mean),
            "Max": fmt(c.max),
            "Most frequent": ", ".join(f"{v} ({n})" for v, n in c.top_values[:3]),
            "Formatting hints": c.formatting_issue_count,
        })
    return pd.DataFrame(rows)
