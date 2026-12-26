"""Page 1 - Home: introduction, file upload and feature overview."""

import streamlit as st

from config import settings
from modules import history
from utils import loaders, session_manager, ui
from utils.helpers import file_fingerprint, format_bytes, format_int

ui.page_header(settings.APP_NAME, settings.APP_TAGLINE, eyebrow="Home")

# --- Upload -------------------------------------------------------------------
upload_col, sample_col = st.columns([3, 2], gap="large")

with upload_col:
    st.subheader("Upload a dataset")
    uploaded = st.file_uploader(
        "Drag and drop an Excel or CSV file",
        type=[ext.lstrip(".") for ext in settings.SUPPORTED_EXTENSIONS],
        help=f"Up to {settings.MAX_FILE_SIZE_MB} MB. Your original file is never modified.",
    )
    if uploaded is not None:
        data = uploaded.getvalue()
        # The uploader returns the same file on every rerun; only read it once.
        if st.session_state.get("file_id") != file_fingerprint(data):
            with st.spinner(f"Reading {uploaded.name}..."):
                error = loaders.load_into_session(uploaded.name, data)
            if error:
                st.error(error, icon=":material/error:")
            else:
                st.toast(f"Loaded {uploaded.name}", icon=":material/check_circle:")

with sample_col:
    st.subheader("No file handy?")
    st.caption("Load a synthetic messy dataset to explore the app. All names and values are made up.")
    samples = sorted(p for p in settings.SAMPLE_DIR.glob("*") if p.suffix.lower() in settings.SUPPORTED_EXTENSIONS)
    if samples:
        choice = st.selectbox("Sample file", samples, format_func=lambda p: p.name, label_visibility="collapsed")
        if st.button("Load sample", icon=":material/dataset:", width="stretch"):
            error = loaders.load_into_session(choice.name, choice.read_bytes())
            if error:
                st.error(error, icon=":material/error:")
            else:
                st.rerun()
    else:
        st.caption("Run `python scripts/generate_sample_data.py` to create the sample files.")

# --- Current dataset -------------------------------------------------------------
if session_manager.has_dataset():
    df = session_manager.get_working_df()
    st.success(f"**{st.session_state.file_name}** is loaded and ready.", icon=":material/check_circle:")
    ui.metric_row([
        ("File", st.session_state.file_name, format_bytes(len(st.session_state.file_bytes))),
        ("Worksheet", st.session_state.sheet_name or "CSV", ""),
        ("Rows", format_int(len(df)), ""),
        ("Columns", format_int(df.shape[1]), ""),
    ])
    st.write("")
    if st.button("Open Data Preview", type="primary", icon=":material/arrow_forward:"):
        st.switch_page("app_pages/data_preview.py")

st.divider()

# --- How it works ------------------------------------------------------------------
st.subheader("How it works")
steps = st.columns(5)
for col, (n, title, body) in zip(steps, [
    ("1", "Upload", "Excel or CSV, any worksheet."),
    ("2", "Profile", "Python measures every column."),
    ("3", "Recommend", "AI explains issues and proposes fixes."),
    ("4", "Approve", "You accept, reject or edit each change."),
    ("5", "Export", "Cleaned workbook, audit log and report."),
]):
    with col:
        st.markdown(f"**{n}. {title}**  \n{body}")

st.write("")
st.subheader("Features")
features = [
    ("File upload & preview", "Excel and CSV, sheet selection, type inference, safe previews.", True),
    ("Automated profiling", "Missing values, uniqueness, statistics and top values per column.", True),
    ("Issue detection", "Blanks, duplicates, messy text, invalid dates, numbers stored as text.", True),
    ("AI recommendations", "Context-aware, schema-validated cleaning suggestions with reasons.", True),
    ("Human-in-the-loop cleaning", "Approve, reject or edit every change, with a full audit trail.", True),
    ("Reports & export", "Quality score before and after, multi-sheet Excel export.", True),
    ("Plain-English cleaning", "Describe what you want; it becomes a reviewable plan of safe operations.", True),
    ("Templates, batch & history", "Reuse a plan on new files, clean many files at once, see past runs.", True),
]
for row_start in range(0, len(features), 3):
    for col, (title, body, live) in zip(st.columns(3), features[row_start:row_start + 3]):
        with col:
            ui.feature_tile(title, body, live)
    st.write("")

st.subheader("Recent cleaning projects")
if not settings.HISTORY_ENABLED:
    ui.empty_state("History is switched off (HISTORY_ENABLED=false in .env).")
else:
    try:
        runs = history.list_runs(20)
    except Exception as exc:
        runs = None
        st.caption(f"History is unavailable: {exc}")
    if runs is not None and runs.empty:
        ui.empty_state("No cleaning runs yet. Runs appear here after you apply changes or run a batch.")
    elif runs is not None:
        st.dataframe(runs, hide_index=True, width="stretch",
                     column_config={"Score before": st.column_config.NumberColumn(format="%.1f"),
                                    "Score after": st.column_config.NumberColumn(format="%.1f")})
        st.caption("Only run details are stored (file name, counts, scores), never your data.")
        if st.button("Clear history", icon=":material/delete_sweep:"):
            history.clear_runs()
            st.rerun()
