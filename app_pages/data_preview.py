"""Page 2 - Data Preview: file info, worksheet selection, preview and column types."""

import pandas as pd
import streamlit as st

from config import settings
from modules.data_profiler import summary_table
from modules.type_inference import TYPE_LABELS
from utils import charts, loaders, session_manager, ui
from utils.helpers import format_bytes, format_int

ui.page_header(
    "Data Preview",
    "Check that the file was read correctly before any analysis. Nothing here changes your data.",
    eyebrow="Workspace",
)

if not session_manager.has_file():
    ui.empty_state("No dataset loaded yet. Upload a file on the Home page to get started.")
    st.write("")
    st.page_link("app_pages/dashboard.py", label="Go to Home", icon=":material/upload:")
    st.stop()

file_name: str = st.session_state.file_name
file_bytes: bytes = st.session_state.file_bytes
info = loaders.inspect_file(file_name, file_bytes)

# --- Worksheet selection ------------------------------------------------------------
if info.file_type == "excel" and len(info.sheet_names) > 1:
    current = st.session_state.sheet_name or info.sheet_names[0]
    chosen = st.selectbox(
        f"This workbook has {len(info.sheet_names)} worksheets. Choose the one to clean:",
        info.sheet_names,
        index=info.sheet_names.index(current) if current in info.sheet_names else 0,
    )
    if chosen != current:
        with st.spinner(f"Reading worksheet '{chosen}'..."):
            error = loaders.load_into_session(file_name, file_bytes, chosen)
        if error:
            st.error(error, icon=":material/error:")
            st.stop()
        st.rerun()

df = session_manager.get_original_df()
if df is None:
    st.warning("The file is uploaded but no table could be read from it.", icon=":material/warning:")
    st.stop()

overview = loaders.types_overview(st.session_state.file_id, st.session_state.sheet_name, df)
missing_cells = int(overview["Missing"].sum())
total_cells = df.shape[0] * df.shape[1]

# --- Dataset summary -------------------------------------------------------------------
ui.metric_row([
    ("File name", file_name, info.extension.lstrip(".").upper()),
    ("File size", format_bytes(info.size_bytes), ""),
    ("Worksheet", st.session_state.sheet_name or "CSV (single table)", ""),
])
st.write("")
ui.metric_row([
    ("Rows", format_int(len(df)), ""),
    ("Columns", format_int(df.shape[1]), ""),
    ("Missing cells", format_int(missing_cells), f"{missing_cells / total_cells:.1%} of all cells" if total_cells else ""),
])

if st.session_state.load_warnings:
    with st.expander(f"Notes from reading the file ({len(st.session_state.load_warnings)})", icon=":material/info:"):
        for note in st.session_state.load_warnings:
            st.markdown(f"- {note}")

st.write("")
tab_preview, tab_columns, tab_profile = st.tabs(["Data preview", "Columns & inferred types", "Column profile"])

# --- Preview tab ------------------------------------------------------------------------
with tab_preview:
    c1, c2 = st.columns([1, 3])
    with c1:
        n_rows = st.number_input(
            "Rows to show",
            min_value=5,
            max_value=min(settings.MAX_PREVIEW_ROWS, max(5, len(df))),
            value=min(settings.DEFAULT_PREVIEW_ROWS, max(5, len(df))),
            step=25,
            help=f"At most {settings.MAX_PREVIEW_ROWS:,} rows are sent to the browser, however big the file is.",
        )
    with c2:
        cols = st.multiselect("Columns", list(df.columns), placeholder="All columns")
    shown = df[cols] if cols else df
    st.dataframe(ui.to_display_frame(shown.head(int(n_rows))), width="stretch", height=420)
    st.caption(f"Showing the first {min(int(n_rows), len(df)):,} of {len(df):,} rows. Values are shown exactly as read.")

# --- Columns tab --------------------------------------------------------------------------
with tab_columns:
    counts = overview["Inferred type"].value_counts()
    order = [TYPE_LABELS[k] for k in ("number", "formatted_number", "date", "boolean", "text", "mixed", "empty")]
    present = [t for t in order if t in counts.index]
    for col, type_label in zip(st.columns(len(present)), present):
        with col:
            ui.metric_card(type_label, str(int(counts[type_label])), "columns")
    st.write("")
    st.dataframe(
        overview,
        width="stretch",
        hide_index=True,
        column_config={
            "Type confidence": st.column_config.ProgressColumn(
                "Type confidence",
                help="Share of sampled values that match the inferred type. Low values hint at messy data.",
                min_value=0.0,
                max_value=1.0,
                format="percent",
            ),
        },
    )
    st.caption(
        "Types are inferred from up to "
        f"{settings.TYPE_INFERENCE_SAMPLE_SIZE:,} non-missing values per column. "
        "Blank cells and tokens such as 'N/A' or 'null' count as missing. "
        "'Number (formatted as text)' means values like '₹50,000' that will need converting, and "
        "'Mixed' means no single type covers 90% of values. Both are flagged for review on the Data Quality page."
    )

# --- Profile tab ---------------------------------------------------------------------------
with tab_profile:
    prof = loaders.profile(st.session_state.file_id, st.session_state.sheet_name, df)
    st.dataframe(
        summary_table(prof),
        width="stretch",
        hide_index=True,
        column_config={
            "Missing %": st.column_config.ProgressColumn("Missing %", min_value=0.0, max_value=1.0, format="percent"),
            "Repeated values": st.column_config.NumberColumn(
                help="Non-missing values that repeat an earlier value. Expected for categories, a red flag for IDs."),
            "Formatting hints": st.column_config.NumberColumn(
                help="Values with stray spaces, plus groups of values that differ only by case or spacing."),
        },
    )
    st.caption("Statistics for numeric columns use only values that convert cleanly (for example '₹50,000' → 50000). "
               "Values such as 'TBD' or '2.5 lakh' are left out of the statistics and counted below.")

    st.markdown("#### Inspect one column")
    name = st.selectbox("Column", [c.name for c in prof.columns], label_visibility="collapsed")
    c = prof.column(name)
    ui.metric_row([
        ("Type", c.type_label, f"{c.type_confidence:.0%} of values agree"),
        ("Missing", format_int(c.missing_count), f"{c.missing_pct:.1f}% of rows"),
        ("Distinct values", format_int(c.unique_count), "all unique" if c.is_unique else f"{c.duplicate_count:,} repeats"),
        ("Formatting hints", format_int(c.formatting_issue_count), "spaces or case variants"),
    ])
    st.write("")
    left, right = st.columns([3, 2], gap="large")
    with left:
        if c.top_values:
            st.plotly_chart(charts.top_values(c.top_values, c.name, c.row_count), width="stretch",
                            config={"displayModeBar": False})
        else:
            ui.empty_state("This column has no values.")
    with right:
        if c.min is not None:
            st.markdown("**Numeric summary**")
            st.dataframe(pd.DataFrame({
                "Statistic": ["Min", "Median", "Mean", "Max", "Std. deviation", "Negative values",
                              "Converted cleanly", "Could not convert"],
                "Value": [f"{c.min:,.2f}", f"{c.median:,.2f}", f"{c.mean:,.2f}", f"{c.max:,.2f}", f"{c.std:,.2f}",
                          f"{c.negative_count:,}", f"{c.numeric_parsed:,}", f"{c.numeric_unparsed:,}"],
            }), hide_index=True, width="stretch")
        if c.case_variant_examples:
            st.markdown("**Values that differ only by case or spacing**")
            for group in c.case_variant_examples:
                st.markdown("- " + " · ".join(f"`{v!r}`" if v != v.strip() else f"`{v}`" for v in group))
        if c.leading_trailing_space or c.multiple_spaces:
            st.markdown(f"**Whitespace**: {c.leading_trailing_space:,} value(s) with leading/trailing spaces, "
                        f"{c.multiple_spaces:,} with repeated inner spaces.")
        if c.min is None and not c.case_variant_examples and not c.formatting_issue_count:
            st.caption("No numeric statistics or formatting hints for this column.")
