"""Small, dependency-free helpers shared across the app."""

from __future__ import annotations

import hashlib


def format_bytes(size: int) -> str:
    """Format a byte count for humans, e.g. 1536 -> '1.5 KB'."""
    value = float(size)
    for unit in ("bytes", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{int(value)} {unit}" if unit == "bytes" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def format_int(n: int) -> str:
    """Format an integer with thousands separators, e.g. 12345 -> '12,345'."""
    return f"{n:,}"


def file_fingerprint(data: bytes) -> str:
    """A short, stable id for a file's content (used to detect re-uploads)."""
    return hashlib.sha256(data).hexdigest()[:16]
