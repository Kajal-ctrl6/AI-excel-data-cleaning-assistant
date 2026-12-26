"""Page 6 - Reports & Export: quality dashboard (before vs after) and downloads."""

from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from config import settings
from modules import quality_score as qs
from modules import report_generator as rg
from modules.issue_detector import CATEGORY_LABELS, suggest_key_columns
from utils import charts, loaders, session_manager, ui
from utils.helpers import format_int

ui.page_header(
    "Reports & Export",
    "How much better the data is, what is left, and the files to take away.",
    eyebrow="Deliver",
)

if not session_manager.has_dataset():
    ui.empty_state("No dataset loaded yet. Upload a file on the Home page to get started.")
    st.write("")
    st.page_link("app_pages/dashboard.py", label="Go to Home", icon=":material/upload:")
    st.stop()

original = session_manager.get_original_df()
file_id, sheet = st.session_state.file_id, st.session_state.sheet_name
prof = loaders.profile(file_id, sheet, original)
keys = session_manager.get_key_columns()
keys = suggest_key_columns(prof) if keys is None else keys
issues_before = loaders.issues(file_id, sheet, tuple(keys), original)
result = st.session_state.cleaning_result
report = st.session_state.validation_report
recs = session_manager.get_recommendations()

before = qs.compute_quality(original, issues_before, keys)
if result is not None:
    cleaned = result.df
    after = qs.compute_quality(cleaned.reset_index(drop=True), report.issues_after, keys)
else:
    cleaned, after = original, None
    st.info("No cleaning has been applied yet, so this shows the original data only. Apply approved changes in the "
            "Cleaning Workspace to see before-and-after results.", icon=":material/info:")

# --- Score hero ------------------------------------------------------------------------------------------
c1, c2, c3 = st.columns([1, 1, 2], gap="large")
with c1:
    ui.metric_card("Quality score before", f"{before.overall:.1f}", "out of 100")
with c2:
    if after:
        delta = after.overall - before.overall
        ui.metric_card("Quality score after", f"{after.overall:.1f}", f"{delta:+.1f} points")
    else:
        ui.metric_card("Quality score after", "–", "not cleaned yet")
with c3:
    st.caption(qs.DISCLAIMER)
    with st.expander("How the score is calculated", icon=":material/calculate:"):
        st.markdown(
            "Each dimension is the percentage of cells (or rows) that pass its checks. The overall score is a weighted "
            "average; weights are set in `config/settings.py` (`QUALITY_WEIGHTS`) and re-normalised over the "
            "dimensions that apply."
        )
        st.dataframe(qs.comparison_table(before, after), hide_index=True, width="stretch")

# --- Metrics ---------------------------------------------------------------------------------------------
def _sum(issues, checks=None, categories=None):
    return sum(i.affected_count for i in issues
               if (checks is None or i.check in checks) and (categories is None or i.category in categories))


issues_after = report.issues_after if report else None
status = report.issue_status if report is not None else pd.DataFrame(columns=["Status"])
resolved = int((status["Status"] == "Resolved").sum())


def _pair(b, a):
    return f"{b:,}" if a is None else f"{b:,} → {a:,}"


st.write("")
ui.metric_row([
    ("Records", _pair(len(original), len(cleaned) if result is not None else None), f"{original.shape[1]} columns"),
    ("Missing values", _pair(_sum(issues_before, {"missing_values"}),
                             _sum(issues_after, {"missing_values"}) if issues_after is not None else None), "cells"),
    ("Duplicate records", _pair(_sum(issues_before, {"exact_duplicate_rows"}),
                                _sum(issues_after, {"exact_duplicate_rows"}) if issues_after is not None else None), "exact copies"),
    ("Invalid values", _pair(_sum(issues_before, qs.VALIDITY_CHECKS),
                             _sum(issues_after, qs.VALIDITY_CHECKS) if issues_after is not None else None), "format problems"),
])
st.write("")
ui.metric_row([
    ("Inconsistent categories", _pair(_sum(issues_before, {"category_variants", "inconsistent_booleans"}),
                                      _sum(issues_after, {"category_variants", "inconsistent_booleans"}) if issues_after is not None else None), "rows"),
    ("Issues detected", format_int(len(issues_before)), "before cleaning"),
    ("Issues resolved", format_int(resolved) if report else "–", "fully fixed"),
    ("Issues remaining", format_int(len(status) - resolved) if report else format_int(len(issues_before)),
     "flagged, partial or by choice"),
])

# --- Charts --------------------------------------------------------------------------------------------------
st.write("")
left, right = st.columns(2, gap="large")
with left:
    st.plotly_chart(charts.quality_comparison(qs.comparison_table(before, after)), width="stretch",
                    config={"displayModeBar": False})
with right:
    cat_before = pd.Series({CATEGORY_LABELS[c]: _sum(issues_before, categories={c}) for c in CATEGORY_LABELS})
    cat_after = pd.Series({CATEGORY_LABELS[c]: _sum(issues_after, categories={c}) for c in CATEGORY_LABELS}) \
        if issues_after is not None else None
    cat_before = cat_before[(cat_before > 0) | ((cat_after > 0) if cat_after is not None else False)]
    st.plotly_chart(charts.issues_comparison(cat_before, cat_after[cat_before.index] if cat_after is not None else None),
                    width="stretch", config={"displayModeBar": False})
left, right = st.columns(2, gap="large")
with left:
    st.plotly_chart(charts.column_scores((after or before).per_column,
                                         "Column quality " + ("after cleaning" if after else "(original)")),
                    width="stretch", config={"displayModeBar": False})
with right:
    st.markdown("**Column-level metrics**")
    st.dataframe((after or before).per_column, hide_index=True, width="stretch",
                 column_config={c: st.column_config.ProgressColumn(c, min_value=0, max_value=100, format="%.1f")
                                for c in ["Completeness", "Validity", "Consistency", "Accuracy", "Column score"]})
    st.caption("Accuracy is blank for columns without a plausibility rule (non-numeric columns).")

# --- Remaining issues ---------------------------------------------------------------------------------------
st.markdown("#### Remaining issues")
if report is not None:
    remaining = status[status["Status"] != "Resolved"]
    if remaining.empty:
        st.success("Every detected issue was resolved.", icon=":material/check_circle:")
    else:
        st.dataframe(remaining, hide_index=True, width="stretch")
else:
    st.caption("Shown after cleaning.")

# --- Downloads ------------------------------------------------------------------------------------------------
st.markdown("#### Downloads")
stem = Path(st.session_state.file_name).stem + (f"_{sheet}" if sheet else "")
export_key = (file_id, sheet, result.created_at if result else "original")
cache = st.session_state.get("export_cache")
if not cache or cache["key"] != export_key:
    meta = {"file_name": st.session_state.file_name, "sheet_name": sheet,
            "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "rows": f"{len(original):,} → {len(cleaned):,}" if result else f"{len(original):,}"}
    with st.spinner("Preparing export files..."):
        cache = {
            "key": export_key,
            "xlsx": rg.build_workbook(original, cleaned, recs, result, report, before, after, meta),
            "csv": rg.to_csv_bytes(cleaned),
            "quality": rg.quality_summary_csv(before, after),
            "html": rg.html_report(meta, before, after, recs, result, report),
        }
    st.session_state.export_cache = cache

d1, d2, d3, d4 = st.columns(4)
d1.download_button("Cleaned Excel workbook", cache["xlsx"], f"{stem}_cleaned.xlsx", type="primary",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                   icon=":material/table:", width="stretch")
d2.download_button("Cleaned CSV", cache["csv"], f"{stem}_cleaned.csv", mime="text/csv",
                   icon=":material/csv:", width="stretch")
d3.download_button("Quality summary (CSV)", cache["quality"], f"{stem}_quality_summary.csv", mime="text/csv",
                   icon=":material/analytics:", width="stretch")
d4.download_button("Cleaning report (HTML)", cache["html"], f"{stem}_cleaning_report.html", mime="text/html",
                   icon=":material/description:", width="stretch")
st.caption(
    "The workbook has six sheets: Cleaned_Data (changed cells green, flags amber, standardised dates as real Excel "
    "dates), Original_Data, Cleaning_Log, Change_Details, Data_Quality_Report and Remaining_Issues. Open the HTML "
    "report in a browser and print it to PDF if you need a PDF. Formulas and original formatting are not carried "
    "over (see README)."
)
