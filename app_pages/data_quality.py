"""Data Quality page: detected issues and profile overview."""

import pandas as pd
import streamlit as st

from modules.data_profiler import summary_table
from modules.issue_detector import CATEGORY_LABELS, issues_table, suggest_key_columns
from utils import charts, loaders, session_manager, ui
from utils.helpers import format_int

ui.page_header(
    "Data Quality Analysis",
    "What is wrong with the data, where, and why it matters. Detection only; nothing is changed.",
    eyebrow="Analyse",
)

if not session_manager.has_dataset():
    ui.empty_state("No dataset loaded yet. Upload a file on the Home page to get started.")
    st.write("")
    st.page_link("app_pages/dashboard.py", label="Go to Home", icon=":material/upload:")
    st.stop()

df = session_manager.get_original_df()
file_id, sheet = st.session_state.file_id, st.session_state.sheet_name
prof = loaders.profile(file_id, sheet, df)

# --- Detection settings ---------------------------------------------------------------
suggested_keys = suggest_key_columns(prof)
current_keys = session_manager.get_key_columns()
with st.expander("Detection settings", icon=":material/tune:"):
    chosen_keys = st.multiselect(
        "Key (identifier) columns",
        list(df.columns),
        default=suggested_keys if current_keys is None else current_keys,
        help="Values in these columns should be unique, such as an employee ID or order number. "
             "Repeated values are reported as possible duplicates.",
    )
    if suggested_keys:
        st.caption("Suggested automatically: " + ", ".join(suggested_keys))
    st.caption("Thresholds (outlier sensitivity, fuzzy-match scores, date range) live in `config/settings.py`.")
if chosen_keys != (suggested_keys if current_keys is None else current_keys):
    session_manager.set_key_columns(chosen_keys)

with st.spinner("Checking data quality..."):
    issues = loaders.issues(file_id, sheet, tuple(chosen_keys), df)
table = issues_table(issues)

# --- Headline metrics ----------------------------------------------------------------------
n_high = int((table["Severity"] == "High").sum())
n_review = int((table["Needs review"] == "Yes").sum())
ui.metric_row([
    ("Records", format_int(prof.row_count), f"{prof.column_count} columns"),
    ("Issues detected", format_int(len(issues)), f"across {table['Column'].nunique()} columns / row groups"),
    ("High severity", format_int(n_high), "fix or review first"),
    ("Need your review", format_int(n_review), "uncertain, never auto-applied"),
])
st.write("")

tab_issues, tab_profile = st.tabs(["Detected issues", "Profile overview"])

# --- Issues tab ------------------------------------------------------------------------------
with tab_issues:
    if not issues:
        st.success("No data-quality issues were detected.", icon=":material/check_circle:")
    else:
        left, right = st.columns([2, 3], gap="large")
        with left:
            st.plotly_chart(charts.issues_by_category(table), width="stretch", config={"displayModeBar": False})
        with right:
            sev_counts = table["Severity"].value_counts()
            st.markdown("**Severity guide**")
            st.markdown(
                f"- **High** ({int(sev_counts.get('High', 0))}): wrong or unusable values, such as invalid dates, "
                "text in number columns or duplicate records.\n"
                f"- **Medium** ({int(sev_counts.get('Medium', 0))}): values that will break analysis until "
                "standardised, such as mixed formats, currency text or outliers.\n"
                f"- **Low** ({int(sev_counts.get('Low', 0))}): cosmetic but worth fixing, such as stray spaces "
                "or capitalisation."
            )
            st.caption("Detection is rule-based and deterministic: the same file always gives the same issues.")

        f1, f2, f3 = st.columns(3)
        with f1:
            sev_filter = st.multiselect("Severity", ["High", "Medium", "Low"], placeholder="All severities")
        with f2:
            cat_filter = st.multiselect("Category", sorted(table["Category"].unique()), placeholder="All categories")
        with f3:
            col_filter = st.multiselect("Column", sorted(table["Column"].unique()), placeholder="All columns")
        mask = pd.Series(True, index=table.index)
        if sev_filter:
            mask &= table["Severity"].isin(sev_filter)
        if cat_filter:
            mask &= table["Category"].isin(cat_filter)
        if col_filter:
            mask &= table["Column"].isin(col_filter)
        shown = table[mask]

        st.dataframe(shown, hide_index=True, width="stretch",
                     column_config={"Issue": st.column_config.TextColumn(width="large")})

        st.markdown("#### Issue details")
        by_id = {i.id: i for i in issues}
        for issue_id in shown["ID"]:
            issue = by_id[issue_id]
            icon = {"high": ":material/error:", "medium": ":material/warning:", "low": ":material/info:"}[issue.severity]
            with st.expander(f"{issue.id} · {issue.title}", icon=icon):
                st.markdown(issue.description)
                st.markdown(
                    f"**Category:** {CATEGORY_LABELS[issue.category]} &nbsp;·&nbsp; "
                    f"**Affected:** {issue.affected_count:,} &nbsp;·&nbsp; "
                    f"**Suggested action:** `{issue.suggested_action}` &nbsp;·&nbsp; "
                    f"**Needs review:** {'yes' if issue.requires_review else 'no, safe to apply'}"
                )
                mapping = issue.details.get("mapping")
                if mapping:
                    conf = issue.details.get("confidence", {})
                    method = issue.details.get("method", {})
                    st.markdown("**Proposed mapping**")
                    st.dataframe(pd.DataFrame({
                        "Current value": [repr(k) if k != k.strip() else k for k in mapping],
                        "Proposed value": list(mapping.values()),
                        "Match type": [method.get(k, "boolean style") if isinstance(method, dict) else "" for k in mapping],
                        "Confidence": [conf.get(k) if isinstance(conf, dict) else conf for k in mapping],
                    }), hide_index=True, width="stretch",
                        column_config={"Confidence": st.column_config.ProgressColumn(
                            min_value=0.0, max_value=1.0, format="percent")})
                elif issue.examples:
                    st.markdown("**Examples:** " + " · ".join(f"`{e}`" for e in issue.examples))
                if issue.rows:
                    rows = [r for r in issue.rows if r in df.index][:50]
                    sample = df.loc[rows]
                    if issue.column:
                        sample = sample[[issue.column] + [c for c in df.columns if c != issue.column][:4]]
                    sample = sample.copy()
                    sample.insert(0, "Row #", sample.index + 2)  # Excel row number (header is row 1)
                    st.caption(f"Affected rows (first {len(rows)} of {len(issue.rows):,}; Row # matches Excel):")
                    st.dataframe(ui.to_display_frame(sample), hide_index=True, width="stretch", height=min(300, 38 + 35 * len(rows)))

        st.info("**Next:** on **AI Recommendations**, the AI reviews these issues with a compact profile of the data, explains what each "
                "column means, catches synonyms rules miss (HR = Human Resources, Bombay = Mumbai) and turns everything "
                "into recommendations you approve.", icon=":material/auto_awesome:")

# --- Profile tab -------------------------------------------------------------------------------
with tab_profile:
    summary = summary_table(prof)
    ui.metric_row([
        ("Missing cells", format_int(prof.missing_cells), f"{prof.missing_pct:.1f}% of all cells"),
        ("Exact duplicate rows", format_int(prof.exact_duplicate_rows),
         f"{prof.exact_duplicate_rows / prof.row_count:.1%} of rows" if prof.row_count else ""),
        ("Empty columns", format_int(len(prof.empty_columns)), ", ".join(prof.empty_columns)[:40]),
    ])
    st.write("")
    left, right = st.columns(2, gap="large")
    with left:
        st.plotly_chart(charts.missing_by_column(summary), width="stretch", config={"displayModeBar": False})
    with right:
        st.plotly_chart(charts.uniqueness_by_column(summary), width="stretch", config={"displayModeBar": False})
    st.caption("Missing includes blank cells and placeholder text such as 'N/A', 'null' or '-'. "
               "A column at 100% distinct is a likely identifier; an identifier below 100% has repeated IDs.")
    if prof.exact_duplicate_rows:
        st.markdown("**Exact duplicate rows** (all copies shown together; Row # matches Excel)")
        mask = df.astype(str).duplicated(keep=False)
        dups = df[mask].copy()
        dups.insert(0, "Row #", dups.index + 2)
        dups = dups.sort_values(list(df.columns[:3]) + ["Row #"])
        st.dataframe(ui.to_display_frame(dups.head(500)), hide_index=True, width="stretch")
