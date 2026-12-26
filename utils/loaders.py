"""Cached wrappers around the file handler and type inference.

``st.cache_data`` remembers results for the same inputs, so switching pages or
moving a slider does not re-read a 40 MB workbook. Caching lives here, not in
``modules/``, so the core modules stay free of Streamlit.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules import file_handler, type_inference


@st.cache_data(show_spinner=False, max_entries=8)
def inspect_file(file_name: str, data: bytes) -> file_handler.WorkbookInfo:
    return file_handler.inspect_file(file_name, data)


@st.cache_data(show_spinner=False, max_entries=8)
def read_table(file_name: str, data: bytes, sheet_name: str | None) -> file_handler.LoadedDataset:
    return file_handler.read_table(file_name, data, sheet_name)


@st.cache_data(show_spinner=False, max_entries=16)
def types_overview(file_id: str, sheet_name: str | None, _df: pd.DataFrame) -> pd.DataFrame:
    """Cached per (file, sheet). The leading underscore tells Streamlit not to hash ``_df``."""
    return type_inference.types_overview(_df)


def load_into_session(file_name: str, data: bytes, sheet_name: str | None = None) -> str | None:
    """Read a file (or one of its sheets) and store it in the session.

    Returns ``None`` on success, or a user-friendly error message.
    This is the single entry point pages use to load data.
    """
    from utils import session_manager  # local import avoids a circular import

    try:
        inspect_file(file_name, data)  # validates type, size, emptiness, corruption
        dataset = read_table(file_name, data, sheet_name)
    except file_handler.FileHandlingError as exc:
        return str(exc)
    except Exception as exc:  # last-resort guard so the UI never shows a traceback
        return f"Unexpected error while reading '{file_name}': {type(exc).__name__}: {exc}"

    session_manager.store_upload(file_name, data)
    session_manager.store_dataset(dataset)
    return None


@st.cache_data(show_spinner=False, max_entries=16)
def profile(file_id: str, sheet_name: str | None, _df: pd.DataFrame):
    """Cached dataset profile per (file, sheet)."""
    from modules import data_profiler

    return data_profiler.profile_dataset(_df)


@st.cache_data(show_spinner=False, max_entries=16)
def issues(file_id: str, sheet_name: str | None, key_columns: tuple[str, ...], _df: pd.DataFrame):
    """Cached issue detection per (file, sheet, key columns)."""
    from modules import issue_detector

    return issue_detector.detect_issues(_df, list(key_columns), profile(file_id, sheet_name, _df))
