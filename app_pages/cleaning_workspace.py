"""Page 5 - Cleaning Workspace: preview approved steps, apply them, compare before and after."""

import pandas as pd
import streamlit as st

from modules import cleaning_engine as ce
from modules.issue_detector import suggest_key_columns
from utils import actions, loaders, session_manager, ui
from utils.helpers import format_int

ui.page_header(
    "Cleaning Workspace",
    "Preview each approved change, apply them in one go, and check the result. Your original data is never modified.",
    eyebrow="Clean",
)

if not session_manager.has_dataset():
    ui.empty_state("No dataset loaded yet. Upload a file on the Home page to get started.")
    st.write("")
    st.page_link("app_pages/dashboard.py", label="Go to Home", icon=":material/upload:")
    st.stop()

recs = session_manager.get_recommendations()
if not recs:
    ui.empty_state("No recommendations yet. Generate and review them on the AI Recommendations page first.")
    st.write("")
    st.page_link("app_pages/ai_recommendations.py", label="Go to AI Recommendations", icon=":material/auto_awesome:")
    st.stop()

original = session_manager.get_original_df()
file_id, sheet = st.session_state.file_id, st.session_state.sheet_name
prof = loaders.profile(file_id, sheet, original)
keys = session_manager.get_key_columns()
keys = suggest_key_columns(prof) if keys is None else keys
issues = loaders.issues(file_id, sheet, tuple(keys), original)
issues_by_id = {i.id: i for i in issues}

approved = sorted([r for r in recs if r.decision == "approved"], key=lambda r: (ce.ACTION_ORDER.index(r.action), r.id))
blocked = [(r, ce.is_blocked(r)) for r in approved if ce.is_blocked(r)]
runnable = [r for r in approved if not ce.is_blocked(r)]
not_approved = [r for r in recs if r.decision != "approved"]

# --- Plan -----------------------------------------------------------------------------------------
ui.metric_row([
    ("Approved steps", format_int(len(runnable)), "will be applied in this order"),
    ("Waiting for input", format_int(len(blocked)), "approved but need an answer"),
    ("Not applied", format_int(len(not_approved)), "pending or rejected"),
])
st.session_state.allow_row_deletion = st.toggle(
    "Allow deleting rows (exact duplicates only)", value=st.session_state.allow_row_deletion,
    help="Turn off to guarantee no record is removed, even if a duplicate-removal step is approved.")
if not st.session_state.allow_row_deletion:
    st.caption("Row deletion is off: duplicate removal steps will be skipped and listed as not applied.")
for rec, reason in blocked:
    st.warning(f"{rec.id} ({rec.column}): {reason}. Answer it on the AI Recommendations page.", icon=":material/help:")

st.markdown("#### Execution plan")
st.caption("Value fixes run first, then duplicate removal, then flags, so flags are computed on cleaned values.")
if not runnable:
    ui.empty_state("No approved recommendations to apply yet.")
    st.page_link("app_pages/ai_recommendations.py", label="Review recommendations", icon=":material/auto_awesome:")
    st.stop()

for n, rec in enumerate(runnable, start=1):
    with st.expander(f"Step {n} · {rec.id} · {rec.column or 'whole rows'} · {rec.action} · {rec.affected_rows:,} row(s)"):
        st.markdown(rec.reason)
        try:
            table, result = ce.preview_step(original, rec, issues_by_id)
        except Exception as exc:
            st.error(f"Preview failed: {exc}")
            continue
        st.caption("Preview of this step on the original data (first 50 affected rows; Row # matches Excel).")
        if table.empty:
            st.info("This step does not change any row.", icon=":material/info:")
        else:
            st.dataframe(ui.to_display_frame(table), hide_index=True, width="stretch", height=min(320, 38 + 35 * len(table)))
        if result.note:
            st.caption(result.note)

c1, c2, _ = st.columns([2, 2, 3])
apply_clicked = c1.button("Apply approved changes", type="primary", icon=":material/play_arrow:", width="stretch")
result = st.session_state.cleaning_result
if result is not None and c2.button("Undo all (back to original)", icon=":material/undo:", width="stretch"):
    session_manager.clear_cleaning()
    st.rerun()

if apply_clicked:
    with st.spinner("Applying approved changes and validating the result..."):
        result, report = actions.apply_and_record(original, recs, issues, keys)
    st.toast(f"Applied {len(result.applied_ids)} step(s)", icon=":material/check_circle:")

result = st.session_state.cleaning_result
report = st.session_state.validation_report
if result is None:
    st.caption("Nothing has been applied yet.")
    st.stop()

applied_now = set(result.applied_ids)
if applied_now != {r.id for r in runnable}:
    st.warning("Your approvals changed since the last run. Click 'Apply approved changes' again to update the result.",
               icon=":material/sync_problem:")

# --- Results -------------------------------------------------------------------------------------------
st.divider()
st.markdown("#### Result")
ui.metric_row([
    ("Steps applied", format_int(len(result.applied_ids)), f"at {result.created_at[11:16]}"),
    ("Cells changed", format_int(int(result.log["Cells changed"].sum())), ""),
    ("Rows removed", format_int(int(result.log["Rows removed"].sum())), f"{len(original):,} → {len(result.df):,} rows"),
    ("Flag columns added", format_int(len(result.flag_columns)), "values unchanged"),
])
for rid, reason in result.skipped:
    if reason.startswith("failed"):
        st.error(f"{rid}: {reason}", icon=":material/error:")

st.write("")
icons = {"pass": "✅", "warn": "⚠️", "fail": "❌"}
summary = f"{report.count('pass')} passed · {report.count('warn')} warnings · {report.count('fail')} failed"
with st.expander(f"Validation: {summary}", expanded=not report.passed, icon=":material/fact_check:"):
    st.dataframe(pd.DataFrame([{"": icons[c.status], "Check": c.name, "Result": c.detail} for c in report.checks]),
                 hide_index=True, width="stretch")
    st.caption("Warnings are expected when values are unknown or ambiguous: those are kept as they were and listed "
               "under Remaining issues, never guessed.")

tab_compare, tab_changes, tab_log, tab_remaining, tab_cleaned, tab_original = st.tabs(
    ["Before & after", "Changed cells", "Transformation log", "Remaining issues", "Cleaned data", "Original data"])

with tab_compare:
    changed_cols = [c for c in result.changes["Column"].unique() if c != "(entire row)"]
    if not changed_cols:
        st.info("No cell values were changed (only flags or removals).", icon=":material/info:")
    else:
        col = st.selectbox("Column", changed_cols)
        subset = result.changes[result.changes["Column"] == col]
        rows = sorted(subset["Row #"].unique())
        idx = [r - 2 for r in rows if (r - 2) in result.df.index]
        side = pd.DataFrame({
            "Row #": [i + 2 for i in idx],
            "Original": [ce._show(original.at[i, col]) for i in idx],
            "Cleaned": [ce._show(result.df.at[i, col]) for i in idx],
        })
        st.caption(f"{len(rows):,} row(s) changed in '{col}'.")
        st.dataframe(side, hide_index=True, width="stretch")
        before_vc = original[col].map(ce._show).value_counts().head(15)
        after_vc = result.df[col].map(ce._show).value_counts().head(15)
        l, r = st.columns(2)
        l.markdown("**Most common values before**")
        l.dataframe(before_vc.rename("Rows"), width="stretch")
        r.markdown("**Most common values after**")
        r.dataframe(after_vc.rename("Rows"), width="stretch")

with tab_changes:
    st.caption("Every changed cell, with its original value. These also appear in the Change_Details sheet of the exported workbook.")
    col_filter = st.multiselect("Filter columns", sorted(result.changes["Column"].unique()), placeholder="All columns")
    shown = result.changes[result.changes["Column"].isin(col_filter)] if col_filter else result.changes
    st.dataframe(shown, hide_index=True, width="stretch")

with tab_log:
    st.dataframe(result.log, hide_index=True, width="stretch",
                 column_config={"Confidence": st.column_config.ProgressColumn(min_value=0.0, max_value=1.0, format="percent")})
    if result.skipped:
        st.markdown("**Not applied**")
        st.dataframe(pd.DataFrame(result.skipped, columns=["Recommendation", "Reason"]), hide_index=True, width="stretch")

with tab_remaining:
    status = report.issue_status
    counts = status["Status"].value_counts()
    ui.metric_row([(s, format_int(int(counts.get(s, 0))), "") for s in
                   ["Resolved", "Partly resolved", "Flagged for review", "Remaining"]])
    st.write("")
    st.dataframe(status, hide_index=True, width="stretch")
    if report.issues_after:
        st.caption(f"Re-running detection on the cleaned data finds {len(report.issues_after)} issue type(s). Some remain "
                   "by design: rejected recommendations, or values whose correct form is unknown.")

with tab_cleaned:
    st.dataframe(ui.to_display_frame(result.df.head(1000)), width="stretch", height=420)
    st.caption(f"{len(result.df):,} rows × {result.df.shape[1]} columns (first 1,000 shown). Flag columns start with '{ce.FLAG_PREFIX}'.")

with tab_original:
    st.dataframe(ui.to_display_frame(original.head(1000)), width="stretch", height=420)
    st.caption("The data exactly as uploaded. It is never changed.")
