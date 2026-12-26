"""One place that owns everything stored in ``st.session_state``.

Streamlit reruns the whole script on every click, so anything that must
survive a rerun lives in ``st.session_state``. Pages never touch session keys
directly; they call these functions. That keeps key names consistent and
makes the rule "the original dataset is never modified" enforceable.

Stored keys
-----------
file_name, file_bytes, file_id : the uploaded file (raw bytes kept so a
                                 different worksheet can be read later)
sheet_name                     : worksheet currently selected (None for CSV)
original_df                    : the table exactly as read. Never mutated.
working_df                     : a copy that later phases will clean
load_warnings                  : notes produced while reading the file
key_columns                    : identifier columns chosen for duplicate checks
ai_run, recommendations        : the last AI analysis and the validated, user-reviewed plan
cleaning_result, validation_report : output of the cleaning engine and its checks
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules.file_handler import LoadedDataset
from utils.helpers import file_fingerprint

_DEFAULTS: dict[str, object] = {
    "file_name": None,
    "file_bytes": None,
    "file_id": None,
    "sheet_name": None,
    "original_df": None,
    "working_df": None,
    "load_warnings": [],
    "key_columns": None,  # None = use the auto-detected identifier columns
    "ai_run": None,  # modules.ai_engine.AIRun from the last analysis
    "recommendations": [],  # list[modules.schemas.Recommendation], with the user's decisions
    "rejected_recommendations": [],  # (description, reason) pairs the validator refused
    "cleaning_result": None,  # modules.cleaning_engine.CleaningResult (cleaned data + logs)
    "validation_report": None,  # modules.validation_engine.ValidationReport
    "export_cache": None,  # generated download files, keyed by the cleaning run
    "allow_row_deletion": True,  # False when the user said "do not delete any records"
    "nl_plan": None,  # last plain-English plan (modules.schemas.NLPlan) and its request
}


def init_session() -> None:
    """Create any missing keys with their default values. Safe to call often."""
    for key, default in _DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = default.copy() if isinstance(default, list) else default


def store_upload(file_name: str, data: bytes) -> bool:
    """Remember an uploaded file. Returns True if it is a new file.

    Uploading the same file again is a no-op, so the user's sheet choice and
    (in later phases) their review progress are not lost.
    """
    file_id = file_fingerprint(data)
    if st.session_state.get("file_id") == file_id:
        return False
    clear_dataset()
    st.session_state.file_name = file_name
    st.session_state.file_bytes = data
    st.session_state.file_id = file_id
    return True


def store_dataset(dataset: LoadedDataset) -> None:
    """Store a freshly read table as the immutable original plus a working copy."""
    st.session_state.sheet_name = dataset.sheet_name
    st.session_state.original_df = dataset.df
    st.session_state.working_df = dataset.df.copy(deep=True)
    st.session_state.load_warnings = list(dataset.warnings)
    st.session_state.key_columns = None  # a new table needs its own key columns
    clear_recommendations()


def has_file() -> bool:
    return st.session_state.get("file_bytes") is not None


def has_dataset() -> bool:
    return st.session_state.get("original_df") is not None


def get_original_df() -> pd.DataFrame | None:
    """Return a *copy* of the original data, so callers cannot change it by accident."""
    df = st.session_state.get("original_df")
    return None if df is None else df.copy(deep=True)


def get_working_df() -> pd.DataFrame | None:
    return st.session_state.get("working_df")


def clear_dataset() -> None:
    """Forget the current file and everything derived from it."""
    for key, default in _DEFAULTS.items():
        st.session_state[key] = default.copy() if isinstance(default, list) else default


def get_key_columns() -> list[str] | None:
    return st.session_state.get("key_columns")


def set_key_columns(columns: list[str]) -> None:
    st.session_state.key_columns = list(columns)


def store_recommendations(run, accepted: list, rejected: list) -> None:
    clear_cleaning()  # a new plan invalidates the previous cleaning run
    st.session_state.ai_run = run
    st.session_state.recommendations = list(accepted)
    st.session_state.rejected_recommendations = list(rejected)


def get_recommendations() -> list:
    return st.session_state.get("recommendations", [])


def clear_recommendations() -> None:
    st.session_state.ai_run = None
    st.session_state.recommendations = []
    st.session_state.rejected_recommendations = []
    st.session_state.nl_plan = None
    st.session_state.allow_row_deletion = True
    clear_cleaning()


def store_cleaning(result, report) -> None:
    """Keep the cleaned data separately; the original is never touched."""
    st.session_state.cleaning_result = result
    st.session_state.validation_report = report
    st.session_state.working_df = result.df


def clear_cleaning() -> None:
    """Undo all cleaning: the working copy goes back to the original."""
    st.session_state.cleaning_result = None
    st.session_state.validation_report = None
    original = st.session_state.get("original_df")
    st.session_state.working_df = None if original is None else original.copy(deep=True)
