"""Page - Plain-English Cleaning: describe what you want; review the plan; apply it."""

import streamlit as st

from config import settings
from modules import ai_engine, nl_planner, recommendation_validator
from modules.issue_detector import suggest_key_columns
from modules.schemas import ACTION_DESCRIPTIONS
from utils import actions, loaders, session_manager, ui
from utils.helpers import format_int
from utils.rec_cards import date_blocked, render_card, set_decision

EXAMPLE = ("Clean this employee dataset. Standardize department names, remove exact duplicate records, convert "
           "joining dates to DD-MM-YYYY format, and flag missing salary values. Do not delete any records.")

ui.page_header(
    "Plain-English Cleaning",
    "Describe the cleaning you want in your own words. It is translated into the app's predefined, tested "
    "operations, shown to you for approval, and only then executed by Python.",
    eyebrow="Clean",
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

with st.container(border=True):
    request = st.text_area("What should be cleaned?", value=st.session_state.get("nl_request", ""), height=110,
                           placeholder=EXAMPLE)
    c1, c2, c3 = st.columns([2, 2, 3])
    has_key = settings.ai_enabled()
    use_ai = c1.toggle("Use the AI model", value=has_key, disabled=not has_key,
                       help="Without an API key, a built-in keyword planner is used.")
    if c2.button("Use the example request", width="stretch"):
        st.session_state.nl_request = EXAMPLE
        st.rerun()
    plan_clicked = c3.button("Plan the cleaning", type="primary", icon=":material/route:", width="stretch",
                             disabled=not request.strip())
    st.caption(f"Columns in this table: {', '.join(df.columns)}")

if plan_clicked:
    st.session_state.nl_request = request
    with st.spinner("Translating your request into supported operations..."):
        try:
            if use_ai:
                context = ai_engine.build_context(df, prof, issues)
                plan = nl_planner.plan_with_ai(request, context, ai_engine.OpenAIProvider())
                planner = f"OpenAI · {settings.OPENAI_MODEL}"
            else:
                plan = nl_planner.plan_offline(request, list(df.columns), issues)
                planner = "Built-in keyword planner (offline)"
        except ai_engine.AIEngineError as exc:
            st.error(str(exc), icon=":material/error:")
            st.stop()
        validated = recommendation_validator.validate_analysis(nl_planner.plan_to_analysis(plan), df, issues,
                                                               source="nl", id_prefix="N")
    # Replace earlier plain-English steps; a step on the same column and action supersedes other sources.
    new_keys = {(r.action, r.column) for r in validated.accepted}
    kept = [r for r in session_manager.get_recommendations()
            if r.source != "nl" and (r.action, r.column) not in new_keys]
    st.session_state.recommendations = kept + validated.accepted
    session_manager.clear_cleaning()
    st.session_state.nl_plan = {"plan": plan, "planner": planner, "rejected": validated.rejected,
                                "prefix": f"nl_{len(st.session_state.get('nl_history', []))}_{hash(request) & 0xffff}"}
    if plan.forbid_row_deletion:
        st.session_state.allow_row_deletion = False

state = st.session_state.get("nl_plan")
if not state:
    st.write("")
    st.markdown("**Things you can ask for**")
    for action, desc in ACTION_DESCRIPTIONS.items():
        st.markdown(f"- `{action}`: {desc}")
    st.caption("Requests outside these operations (for example 'fill missing salaries with the average') are "
               "explained and refused rather than improvised.")
    st.stop()

plan, prefix = state["plan"], state["prefix"]
nl_recs = [r for r in session_manager.get_recommendations() if r.source == "nl"]

st.markdown("#### The plan")
st.caption(f"Planned by: {state['planner']}")
st.markdown(f"**Understood:** {plan.understood_request}")
if plan.forbid_row_deletion:
    st.info("You asked not to delete any records: row deletion is switched off for this cleaning run.",
            icon=":material/lock:")
for item in plan.unsupported_requests:
    st.warning(item, icon=":material/block:")
for q in plan.clarifications:
    st.info(q, icon=":material/help:")
for label, reason in state["rejected"]:
    st.caption(f"Dropped by the validator: {label}: {reason}")

if not nl_recs:
    ui.empty_state("No supported operations were found in this request. Try naming a column and an action, "
                   "e.g. 'trim spaces in Location'.")
    st.stop()

b1, b2, _ = st.columns([2, 2, 3])
b1.button("Approve all steps", on_click=set_decision, args=(nl_recs, prefix, "approved"), width="stretch")
b2.button("Reset to pending", on_click=set_decision, args=(nl_recs, prefix, "pending"), width="stretch")
for rec in nl_recs:
    render_card(rec, prefix)

approved = [r for r in nl_recs if r.decision == "approved" and not date_blocked(r)]
others = [r for r in session_manager.get_recommendations() if r.source != "nl" and r.decision == "approved"]
st.divider()
st.markdown(f"**{len(approved)}** of {len(nl_recs)} planned step(s) approved"
            + (f", plus {len(others)} approved step(s) from the AI Recommendations page." if others else "."))
if st.button("Apply approved steps", type="primary", icon=":material/play_arrow:", disabled=not approved):
    original = session_manager.get_original_df()
    with st.spinner("Applying and validating..."):
        result, report = actions.apply_and_record(original, session_manager.get_recommendations(), issues, keys)
    st.success(f"Applied {len(result.applied_ids)} step(s): {int(result.log['Cells changed'].sum()):,} cells changed, "
               f"{int(result.log['Rows removed'].sum()):,} rows removed, {len(result.flag_columns)} flag column(s) added. "
               f"Validation: {report.count('pass')} passed, {report.count('warn')} warnings, {report.count('fail')} failed.",
               icon=":material/check_circle:")
    for rid, reason in result.skipped:
        if rid.startswith("N"):
            st.caption(f"{rid} not applied: {reason}")
    c1, c2 = st.columns(2)
    with c1:
        st.page_link("app_pages/cleaning_workspace.py", label="See before & after in the Cleaning Workspace",
                     icon=":material/compare:")
    with c2:
        st.page_link("app_pages/reports_export.py", label="Scores and downloads", icon=":material/download:")
st.caption(f"Rows now: {format_int(len(session_manager.get_working_df()))}. Your original data is never modified.")
