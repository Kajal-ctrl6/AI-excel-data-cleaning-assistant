"""Understand how dates are written in a column, without guessing.

For every value we work out its *pattern* (e.g. "NN/NN/YYYY" or
"YYYY-MM-DD") and whether it can be read. For numeric patterns like
05/04/2023 the day/month order is unknown, so we look for evidence in the
same column: a value such as 25/04/2023 proves day-first, 04/25/2023 proves
month-first. If a pattern has no evidence, its values are **ambiguous** and
must be confirmed by the user. The cleaning engine uses the same
functions, applying only the order the user confirmed.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from config import settings
from modules.type_inference import is_missing

_ISO = re.compile(r"^(\d{4})([-/.])(\d{1,2})\2(\d{1,2})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?$")
_NUMERIC = re.compile(r"^(\d{1,2})([-/.])(\d{1,2})\2(\d{2}|\d{4})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?$")
_TEXT_MONTH_FORMATS = (
    "%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%d/%b/%Y", "%d-%b-%y",
    "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y", "%d %b, %Y",
)


@dataclass
class DateValue:
    """How one cell was understood."""

    raw: object
    pattern: str  # e.g. "Excel date", "YYYY-MM-DD", "NN/NN/YYYY", "D-Mon-YYYY", "unparseable"
    status: str  # "valid", "ambiguous", "invalid", "out_of_range"
    value: dt.date | None = None  # only set when status == "valid"
    reason: str = ""


@dataclass
class ColumnDateAnalysis:
    column: str
    values: dict[int, DateValue]  # row index -> analysis (missing cells skipped)
    pattern_counts: dict[str, int]
    order_by_pattern: dict[str, str]  # numeric pattern -> "day_first", "month_first", "unknown", "conflict"

    def rows_with(self, status: str) -> list[int]:
        return [i for i, v in self.values.items() if v.status == status]

    @property
    def date_patterns(self) -> list[str]:
        return [p for p in self.pattern_counts if p != "unparseable"]


def _safe_date(year: int, month: int, day: int) -> dt.date | None:
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def _expand_year(y: str) -> int:
    year = int(y)
    if len(y) == 2:  # two-digit years: 00-69 -> 2000s, 70-99 -> 1900s (Excel's rule is similar)
        year += 2000 if year < 70 else 1900
    return year


def _in_range(d: dt.date) -> bool:
    return settings.DATE_MIN_YEAR <= d.year <= settings.DATE_MAX_YEAR


def _numeric_pattern(sep: str, year_len: int) -> str:
    return f"NN{sep}NN{sep}{'YYYY' if year_len == 4 else 'YY'}"


def _classify_text(text: str) -> tuple[str, dt.date | None, tuple[int, int] | None, str]:
    """Return (pattern, date_if_unambiguous, numeric_parts, reason)."""
    m = _ISO.match(text)
    if m:
        y, sep, mo, d = m.groups()
        pattern = f"YYYY{sep}MM{sep}DD"
        date = _safe_date(int(y), int(mo), int(d))
        return pattern, date, None, "" if date else "not a real calendar date"

    m = _NUMERIC.match(text)
    if m:
        a, sep, b, y = m.groups()
        return _numeric_pattern(sep, len(y)), None, (int(a), int(b)), ""

    for fmt in _TEXT_MONTH_FORMATS:
        try:
            return "text month", dt.datetime.strptime(text, fmt).date(), None, ""
        except ValueError:
            continue
    return "unparseable", None, None, "not recognised as a date"


def analyse_dates(series: pd.Series, assume_order: str | None = None) -> ColumnDateAnalysis:
    """Analyse every non-missing value of a column. Does not modify the series.

    ``assume_order`` ("day_first" or "month_first") is the user's answer for
    ambiguous values. It is only used where the data itself does not prove the
    order; values that contradict it remain invalid rather than being forced.
    """
    first_pass: dict[int, tuple] = {}
    evidence: dict[str, set[str]] = defaultdict(set)

    for idx, raw in series.items():
        if is_missing(raw):
            continue
        if isinstance(raw, (dt.datetime, dt.date, pd.Timestamp, np.datetime64)):
            d = pd.Timestamp(raw).date()
            first_pass[idx] = ("Excel date", d, None, "")
            continue
        text = str(raw).strip()
        pattern, date, parts, reason = _classify_text(text)
        first_pass[idx] = (pattern, date, parts, reason)
        if parts:
            a, b = parts
            if a > 12 >= b:
                evidence[pattern].add("day_first")
            elif b > 12 >= a:
                evidence[pattern].add("month_first")

    order_by_pattern: dict[str, str] = {}
    for pattern in {p for p, _, parts, _ in first_pass.values() if parts}:
        ev = evidence.get(pattern, set())
        order_by_pattern[pattern] = "conflict" if len(ev) > 1 else (next(iter(ev)) if ev else "unknown")

    values: dict[int, DateValue] = {}
    for idx, (pattern, date, parts, reason) in first_pass.items():
        raw = series.at[idx]
        if parts:
            a, b = parts
            year = _expand_year(_NUMERIC.match(str(raw).strip()).group(4))
            order = order_by_pattern[pattern]
            if order in ("unknown", "conflict") and assume_order:
                order = assume_order
            as_dmy, as_mdy = _safe_date(year, b, a), _safe_date(year, a, b)
            if not as_dmy and not as_mdy:
                values[idx] = DateValue(raw, pattern, "invalid", reason="not a real calendar date")
                continue
            if order == "day_first":
                date = as_dmy
            elif order == "month_first":
                date = as_mdy
            elif as_dmy and as_mdy and as_dmy != as_mdy:
                values[idx] = DateValue(raw, pattern, "ambiguous",
                                        reason=f"could be {as_dmy:%d %b %Y} or {as_mdy:%d %b %Y}")
                continue
            else:
                date = as_dmy or as_mdy  # same either way, e.g. 05/05/2023
            if date is None:
                values[idx] = DateValue(raw, pattern, "invalid", reason="not a real date in this column's day/month order")
                continue
        if date is None:
            values[idx] = DateValue(raw, pattern, "invalid", reason=reason)
        elif not _in_range(date):
            values[idx] = DateValue(raw, pattern, "out_of_range", value=None,
                                    reason=f"year {date.year} is outside {settings.DATE_MIN_YEAR}-{settings.DATE_MAX_YEAR}")
        else:
            values[idx] = DateValue(raw, pattern, "valid", value=date)

    counts = Counter(v.pattern for v in values.values())
    return ColumnDateAnalysis(
        column=str(series.name),
        values=values,
        pattern_counts=dict(counts.most_common()),
        order_by_pattern=order_by_pattern,
    )
