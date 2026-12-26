"""Page 4 - AI Recommendations: understand the data, propose fixes, let the user decide."""

import json

import pandas as pd
import streamlit as st

from config import settings
from modules import ai_engine, recommendation_validator
from modules.issue_detector import suggest_key_columns
from modules.schemas import Recommendation
from utils import loaders, session_manager, ui
from utils.rec_cards import DECISION_LABELS, date_blocked, render_card, set_decision
from utils.helpers import format_int

ui.page_header(
    "AI Recommendations",
    "The AI reads a compact profile of your data, explains it, and proposes fixes from a fixed list of safe "
    "operations. You approve, edit or reject every one.",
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
keys = session_manager.get_key_columns()
keys = suggest_key_columns(prof) if keys is None else keys
issues = loaders.issues(file_id, sheet, tuple(keys), df)

# --- Provider and settings -------------------------------------------------------------------
has_key = settings.ai_enabled()
with st.container(border=True):
    c1, c2 = st.columns([3, 2], gap="large")
    with c1:
        if has_key:
            st.markdown(f"**AI provider:** OpenAI · `{settings.OPENAI_MODEL}`")
            use_ai = st.toggle("Use the AI model", value=True,
                               help="Turn off to get rule-based recommendations without calling the API.")
        else:
            st.markdown("**AI provider:** none configured, so recommendations come from the offline rule engine.")
            if settings.LLM_PROVIDER == "offline":
                st.caption("`LLM_PROVIDER=offline` is set, so nothing is sent to an AI service.")
            else:
                st.caption("Add `OPENAI_API_KEY=...` to `.env` (or to the app's secrets when deployed) and restart to "
                           "enable AI column understanding and synonym detection (e.g. HR = Human Resources).")
            use_ai = False
        instructions = st.text_area(
            "Instructions for the AI (optional)",
            placeholder="e.g. This is an HR employee list from India. Salaries are annual in INR. "
                        "Use DD-MM-YYYY for dates. Do not delete any records.",
            height=90, disabled=not use_ai,
        )
    with c2:
        redact = st.toggle("Hide personal data from the AI", value=settings.AI_REDACT_PERSONAL_DATA,
                           help="Names, emails and phone numbers are sent as shapes only (Asha Rao → Aaaa Aaa).")
        st.markdown(
            f"**What is sent:** column statistics, up to {settings.AI_SAMPLE_VALUES_PER_COLUMN} example values per "
            f"column, the value list of small category columns, and the {len(issues)} detected issues. "
            "Never the full table."
        )
        generate = st.button("Generate recommendations", type="primary", icon=":material/auto_awesome:",
                             width="stretch")

if generate:
    provider = ai_engine.OpenAIProvider() if use_ai else ai_engine.RuleBasedProvider()
    with st.spinner(f"Analysing with {provider.name}..."):
        try:
            run = ai_engine.run_analysis(df, prof, issues, provider, instructions if use_ai else "", redact)
        except ai_engine.AIEngineError as exc:
            st.error(str(exc), icon=":material/error:")
            st.caption("You can switch off 'Use the AI model' to get rule-based recommendations instead.")
            st.stop()
        except Exception as exc:  # schema validation failures and anything unexpected
            st.error(f"The AI response could not be used: {type(exc).__name__}: {exc}", icon=":material/error:")
            st.stop()
        result = recommendation_validator.validate_analysis(run.analysis, df, issues,
                                                            source="ai" if use_ai else "rules")
    # Keep steps that came from a plain-English request or a template; replace the AI/rule ones.
    kept = [r for r in session_manager.get_recommendations() if r.source in ("nl", "template")]
    session_manager.store_recommendations(run, result.accepted + kept, result.rejected)
    st.toast(f"{len(result.accepted)} recommendations ready", icon=":material/check_circle:")

run = st.session_state.ai_run
recs: list[Recommendation] = session_manager.get_recommendations()
if run is None:
    st.write("")
    ui.empty_state("Click 'Generate recommendations' to analyse this dataset.")
    st.stop()

# --- What the AI understood ------------------------------------------------------------------
st.write("")
st.markdown(f"#### What the {'AI' if run.provider.startswith('OpenAI') else 'analysis'} understood")
st.markdown(run.analysis.dataset_description)
st.caption(f"{run.provider} · {run.created_at}" + (f" · {run.batches} batches" if run.batches > 1 else ""))
insights = pd.DataFrame([c.model_dump() for c in run.analysis.columns])
if not insights.empty:
    st.dataframe(
        insights.rename(columns={"column": "Column", "meaning": "Probable meaning", "semantic_type": "Semantic type",
                                 "expected_data_type": "Expected type", "inferred_type_is_appropriate": "Type OK",
                                 "notes": "Notes"}),
        hide_index=True, width="stretch",
    )
for warning in run.analysis.warnings:
    st.warning(warning, icon=":material/warning:")

with st.expander("Transparency: exactly what was sent, and the raw response", icon=":material/visibility:"):
    st.caption("Personal columns hidden from the AI: " + (", ".join(run.context["redacted_columns"]) or "none"))
    t1, t2 = st.tabs(["Sent to the AI", "AI response (before validation)"])
    with t1:
        st.code(json.dumps(run.context, indent=2, ensure_ascii=False, default=str), language="json")
    with t2:
        st.code(run.analysis.model_dump_json(indent=2), language="json")

if st.session_state.rejected_recommendations:
    with st.expander(f"{len(st.session_state.rejected_recommendations)} suggestion(s) rejected by the validator",
                     icon=":material/block:"):
        for label, reason in st.session_state.rejected_recommendations:
            st.markdown(f"- **{label}**: {reason}")

# --- Review -------------------------------------------------------------------------------------
st.markdown("#### Review recommendations")
prefix = f"rec_{run.created_at}"
ai_recs = [r for r in recs if r.source in ("ai", "rules")]
other = len(recs) - len(ai_recs)

counts = pd.Series([r.decision for r in ai_recs]).value_counts() if ai_recs else pd.Series(dtype=int)
ui.metric_row([
    ("Recommendations", format_int(len(ai_recs)), f"{sum(r.source == 'ai' for r in ai_recs)} from AI"),
    ("Approved", format_int(int(counts.get("approved", 0))), ""),
    ("Rejected", format_int(int(counts.get("rejected", 0))), ""),
    ("Pending", format_int(int(counts.get("pending", 0))), f"{sum(r.needs_human_input for r in ai_recs)} need your input"),
])
if other:
    st.caption(f"{other} more step(s) come from a plain-English request or a template; review them on those pages.")
st.write("")
b1, b2, b3, b4 = st.columns(4)
b1.button("Approve confident (≥90%)", on_click=set_decision, args=(ai_recs, prefix, "approved", True), width="stretch",
          help="Approves recommendations with confidence of at least 90% and no open question.")
b2.button("Approve all", on_click=set_decision, args=(ai_recs, prefix, "approved"), width="stretch")
b3.button("Reject all", on_click=set_decision, args=(ai_recs, prefix, "rejected"), width="stretch")
b4.button("Reset to pending", on_click=set_decision, args=(ai_recs, prefix, "pending"), width="stretch")

f1, f2 = st.columns(2)
show_decisions = f1.multiselect("Show", ["Pending", "Approve", "Reject"], placeholder="All decisions")
show_columns = f2.multiselect("Column", sorted({r.column or "(whole rows)" for r in ai_recs}), placeholder="All columns")

for rec in ai_recs:
    if show_decisions and DECISION_LABELS[rec.decision] not in show_decisions:
        continue
    if show_columns and (rec.column or "(whole rows)") not in show_columns:
        continue
    render_card(rec, prefix)

st.divider()
ready = [r for r in ai_recs if r.decision == "approved" and not date_blocked(r)]
st.markdown(f"**{len(ready)}** approved recommendation(s) ready for the Cleaning Workspace.")
st.page_link("app_pages/cleaning_workspace.py", label="Go to the Cleaning Workspace", icon=":material/arrow_forward:")
