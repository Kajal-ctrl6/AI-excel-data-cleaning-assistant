"""Deterministic parsing of individual cell values.

These helpers answer "what number does this text represent?" without guessing.
If a value cannot be read unambiguously, they return ``None`` rather than an
invented number. The profiler uses them for statistics today; the cleaning
engine reuses the same functions, so what you see in the profile
is exactly what a conversion would produce.
"""

from __future__ import annotations

import math
import re

import numpy as np

from modules.type_inference import is_missing

_CURRENCY = re.compile(r"[$€£¥₹]|\b(?:rs\.?|inr|usd|eur|gbp)(?=\s|\d|$)", re.IGNORECASE)
_PLAIN_NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
# Thousands separators must form real groups: western 1,234,567 or Indian 12,34,567. "3,50" (a European
# decimal comma) is NOT read as 350: it is ambiguous, so it is left for a human.
_GROUPED_NUMBER = re.compile(r"^[+-]?\d{1,3}(?:(?:,\d{3})+|(?:,\d{2})*,\d{3})(?:\.\d+)?$")


def to_number(value: object) -> float | None:
    """Convert a cell to a float if it is clearly numeric, else ``None``.

    Handles: real numbers, "45000", "-12.5", "₹50,000", "$1,200.50",
    "Rs. 45000", "12,00,000", "(300)" (accounting negative) and "15%" (-> 15.0).
    Deliberately does NOT handle words ("ten"), units ("2.5 lakh") or anything
    ambiguous; those need a human or an AI-suggested, user-approved rule.
    """
    if isinstance(value, bool) or isinstance(value, np.bool_):
        return None
    if isinstance(value, (int, float, np.integer, np.floating)):
        f = float(value)
        return None if math.isnan(f) or math.isinf(f) else f
    if not isinstance(value, str) or is_missing(value):
        return None

    text = value.strip()
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1].strip()
    text = _CURRENCY.sub("", text).strip()
    if text.endswith("%"):
        text = text[:-1].strip()
    text = text.replace(" ", "")

    if _PLAIN_NUMBER.match(text):
        number = float(text)
    elif _GROUPED_NUMBER.match(text.lstrip("+-")):
        number = float(text.replace(",", ""))
    else:
        return None
    return -abs(number) if negative else number
