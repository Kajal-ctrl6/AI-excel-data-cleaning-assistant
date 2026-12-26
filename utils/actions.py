"""Shared actions that several pages trigger (apply the plan, record history)."""

from __future__ import annotations

import streamlit as st

from modules import cleaning_engine as ce
from modules import history
from modules import quality_score as qs
from modules import validation_engine as ve
from utils import session_manager


def apply_and_record(original, recs, issues, keys, template_name: str | None = None):
    """Apply approved steps from the original data, validate, store in session and log to history."""
    allow = st.session_state.get("allow_row_deletion", True)
    result = ce.apply_plan(original, recs, issues, allow_row_deletion=allow)
    report = ve.validate_cleaning(original, result, recs, issues, keys)
    session_manager.store_cleaning(result, report)
    try:
        before = qs.compute_quality(original, issues, keys)
        after = qs.compute_quality(result.df.reset_index(drop=True), report.issues_after, keys)
        history.record_run(
            file_name=st.session_state.file_name, sheet_name=st.session_state.sheet_name, mode="interactive",
            template_name=template_name, rows_before=len(original), rows_after=len(result.df),
            issues_detected=len(issues), issues_remaining=int((report.issue_status["Status"] != "Resolved").sum()),
            steps_applied=len(result.applied_ids), score_before=before.overall, score_after=after.overall,
        )
    except Exception as exc:  # history is a convenience; never block cleaning because of it
        st.caption(f"Could not save to history: {exc}")
    return result, report
