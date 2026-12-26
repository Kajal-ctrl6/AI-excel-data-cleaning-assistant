"""File handling: turn uploaded bytes into pandas DataFrames, safely.

This module knows nothing about Streamlit. It receives raw bytes plus a file
name and returns plain Python objects, which keeps it easy to unit-test and
reuse (for example from a future API or batch job).

Design decisions
----------------
* **Raw values are preserved.** CSV cells are read as text exactly as written
  (no automatic "NA" -> NaN conversion, no number parsing). Excel cells keep
  the native type stored in the workbook. Type inference happens separately in
  ``modules.type_inference`` so the original data is never altered on read.
* **Every failure becomes a ``FileHandlingError``** with a message that can be
  shown directly to a non-technical user.
"""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from config import settings


class FileHandlingError(Exception):
    """Raised for any problem a user can fix (wrong format, empty file, ...)."""


@dataclass
class WorkbookInfo:
    """What we know about an uploaded file before reading a specific sheet."""

    file_name: str
    file_type: str  # "csv" or "excel"
    extension: str
    size_bytes: int
    sheet_names: list[str] = field(default_factory=list)
    csv_encoding: str | None = None
    csv_delimiter: str | None = None


@dataclass
class LoadedDataset:
    """A single table read from a file, plus metadata about how it was read."""

    df: pd.DataFrame
    file_name: str
    sheet_name: str | None
    size_bytes: int
    warnings: list[str] = field(default_factory=list)

    @property
    def n_rows(self) -> int:
        return len(self.df)

    @property
    def n_cols(self) -> int:
        return self.df.shape[1]


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def get_extension(file_name: str) -> str:
    """Return the lower-case extension of a file name, e.g. ``".xlsx"``."""
    return Path(file_name).suffix.lower()


def validate_upload(file_name: str, data: bytes) -> str:
    """Check extension, size and emptiness. Return the extension if valid."""
    ext = get_extension(file_name)
    if ext not in settings.SUPPORTED_EXTENSIONS:
        allowed = ", ".join(settings.SUPPORTED_EXTENSIONS)
        raise FileHandlingError(
            f"'{file_name}' is not a supported file type. Please upload one of: {allowed}."
        )
    if len(data) == 0:
        raise FileHandlingError(f"'{file_name}' is empty (0 bytes).")
    if len(data) > settings.MAX_FILE_SIZE_BYTES:
        raise FileHandlingError(
            f"'{file_name}' is {len(data) / 1_048_576:.1f} MB, which is above the "
            f"{settings.MAX_FILE_SIZE_MB} MB limit."
        )
    return ext


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------

_ENCODINGS_TO_TRY = ("utf-8-sig", "cp1252", "latin-1")


def _decode_csv(data: bytes) -> tuple[str, str]:
    """Decode CSV bytes, trying common encodings. Returns (text, encoding)."""
    for enc in _ENCODINGS_TO_TRY:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    # latin-1 can decode any byte sequence, so this is effectively unreachable.
    raise FileHandlingError("Could not decode the CSV file's text encoding.")


def _sniff_delimiter(text: str) -> str:
    """Guess the delimiter (comma, semicolon, tab or pipe) from a text sample."""
    sample = text[:20_000]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _read_csv_text(text: str, delimiter: str) -> pd.DataFrame:
    try:
        return pd.read_csv(
            io.StringIO(text),
            sep=delimiter,
            dtype=str,  # keep every cell as written: "₹50,000" stays text
            keep_default_na=False,  # do not silently turn "NA"/"null" into NaN
            skip_blank_lines=True,
        )
    except pd.errors.EmptyDataError as exc:
        raise FileHandlingError("The CSV file has no columns or data.") from exc
    except pd.errors.ParserError as exc:
        raise FileHandlingError(
            "The CSV file could not be parsed. Some rows may have a different number "
            f"of columns than the header. Details: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Excel helpers
# ---------------------------------------------------------------------------

def _excel_engine(ext: str) -> str:
    return "xlrd" if ext == ".xls" else "openpyxl"


def _open_excel(data: bytes, ext: str) -> pd.ExcelFile:
    """Open a workbook, converting low-level errors into friendly ones."""
    try:
        return pd.ExcelFile(io.BytesIO(data), engine=_excel_engine(ext))
    except ImportError as exc:
        raise FileHandlingError(
            "Reading legacy .xls files needs the 'xlrd' package. "
            "Install it with `pip install xlrd`, or save the file as .xlsx."
        ) from exc
    except (zipfile.BadZipFile, ValueError, KeyError, OSError) as exc:
        raise FileHandlingError(
            "This Excel file appears to be corrupted, password-protected, or not a "
            "real Excel workbook. Try opening it in Excel and saving it again."
        ) from exc
    except Exception as exc:  # xlrd raises its own error classes
        raise FileHandlingError(f"Could not open the Excel file: {exc}") from exc


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def inspect_file(file_name: str, data: bytes) -> WorkbookInfo:
    """Validate a file and list its sheets, without reading any table yet.

    For CSV files the single "sheet" is the file itself; we also detect the
    encoding and delimiter here so ``read_table`` can reuse them.
    """
    ext = validate_upload(file_name, data)

    if ext == ".csv":
        text, encoding = _decode_csv(data)
        if not text.strip():
            raise FileHandlingError(f"'{file_name}' contains only blank space.")
        return WorkbookInfo(
            file_name=file_name,
            file_type="csv",
            extension=ext,
            size_bytes=len(data),
            sheet_names=[],
            csv_encoding=encoding,
            csv_delimiter=_sniff_delimiter(text),
        )

    workbook = _open_excel(data, ext)
    sheets = [str(s) for s in workbook.sheet_names]
    if not sheets:
        raise FileHandlingError("The workbook does not contain any worksheets.")
    return WorkbookInfo(
        file_name=file_name,
        file_type="excel",
        extension=ext,
        size_bytes=len(data),
        sheet_names=sheets,
    )


def read_table(file_name: str, data: bytes, sheet_name: str | None = None) -> LoadedDataset:
    """Read one table (a CSV file or one worksheet) into a DataFrame.

    Empty rows and columns that are completely blank are dropped, because they
    are formatting artefacts rather than data. Everything else is untouched.
    """
    info = inspect_file(file_name, data)
    warnings: list[str] = []

    if info.file_type == "csv":
        text, _ = _decode_csv(data)
        df = _read_csv_text(text, info.csv_delimiter or ",")
        if info.csv_encoding not in ("utf-8-sig",):
            warnings.append(
                f"The file is not UTF-8; it was read using the '{info.csv_encoding}' encoding."
            )
        if info.csv_delimiter and info.csv_delimiter != ",":
            shown = "tab" if info.csv_delimiter == "\t" else f"'{info.csv_delimiter}'"
            warnings.append(f"Detected {shown} as the column separator.")
        sheet_used = None
    else:
        sheet_used = sheet_name or info.sheet_names[0]
        if sheet_used not in info.sheet_names:
            raise FileHandlingError(f"Worksheet '{sheet_used}' was not found in the workbook.")
        workbook = _open_excel(data, info.extension)
        try:
            # dtype=object keeps each cell's native Excel value (number, date, text).
            df = pd.read_excel(workbook, sheet_name=sheet_used, dtype=object)
        except Exception as exc:
            raise FileHandlingError(f"Could not read worksheet '{sheet_used}': {exc}") from exc

    df = _drop_fully_empty(df, warnings)
    df = _tidy_headers(df, warnings)

    if df.shape[1] == 0 or len(df) == 0:
        where = f"worksheet '{sheet_used}'" if sheet_used else f"'{file_name}'"
        raise FileHandlingError(f"No data rows were found in {where}.")

    return LoadedDataset(
        df=df,
        file_name=file_name,
        sheet_name=sheet_used,
        size_bytes=info.size_bytes,
        warnings=warnings,
    )


def _is_blank(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _drop_fully_empty(df: pd.DataFrame, warnings: list[str]) -> pd.DataFrame:
    """Remove rows and columns in which every cell is blank."""
    if df.empty:
        return df
    blank = df.map(_is_blank)
    empty_rows = blank.all(axis=1)
    empty_cols = blank.all(axis=0)
    # Keep a blank column if it has a real header: the header itself is information.
    unnamed = pd.Series([str(c).startswith("Unnamed:") for c in df.columns], index=df.columns)
    drop_cols = empty_cols & unnamed
    if empty_rows.any():
        warnings.append(f"Ignored {int(empty_rows.sum())} completely empty row(s).")
    if drop_cols.any():
        warnings.append(f"Ignored {int(drop_cols.sum())} completely empty unnamed column(s).")
    return df.loc[~empty_rows, ~drop_cols].reset_index(drop=True)


def _tidy_headers(df: pd.DataFrame, warnings: list[str]) -> pd.DataFrame:
    """Make column names strings and flag headers that look problematic.

    We only convert names to strings; we do not rename columns. Renaming is a
    cleaning decision for the user to approve in a later phase.
    """
    df.columns = [str(c) for c in df.columns]
    unnamed = [c for c in df.columns if c.startswith("Unnamed:")]
    if unnamed:
        warnings.append(
            f"{len(unnamed)} column(s) have no header and were given placeholder names "
            "such as 'Unnamed: 3'."
        )
    padded = [c for c in df.columns if c != c.strip()]
    if padded:
        warnings.append(
            "Some column names have leading or trailing spaces: "
            + ", ".join(repr(c) for c in padded[:5])
        )
    return df


def preview(df: pd.DataFrame, n_rows: int = settings.DEFAULT_PREVIEW_ROWS) -> pd.DataFrame:
    """Return at most ``n_rows`` rows, so huge files never reach the browser."""
    n_rows = max(1, min(n_rows, settings.MAX_PREVIEW_ROWS))
    return df.head(n_rows)
