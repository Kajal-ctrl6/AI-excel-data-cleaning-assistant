"""Page - Templates & Batch: save a cleaning plan, reuse it, or run it on many files at once."""

import streamlit as st
from pydantic import ValidationError

from config import settings
from modules import history, pipeline, recommendation_validator
from modules import templates as tp
from modules.issue_detector import suggest_key_columns
from utils import loaders, session_manager, ui

ui.page_header(
    "Templates & Batch",
    "Save the steps you approved as a reusable template, apply it to a new file, or clean many files in one go.",
    eyebrow="Automate",
)

tab_save, tab_apply, tab_batch = st.tabs(["Save current plan", "Apply a template", "Batch: many files"])


def _saved_templates() -> list[tp.CleaningTemplate]:
    try:
        return history.list_templates()
    except Exception as exc:
        st.error(f"Could not read saved templates: {exc}")
        return []


def _pick_template(key: str) -> tp.CleaningTemplate | None:
    saved = _saved_templates()
    source = st.radio("Template source", ["Saved templates", "Upload a template file (.json)"], horizontal=True, key=f"{key}_src")
    if source == "Saved templates":
        if not saved:
            st.caption("No saved templates yet. Save one in the first tab, or upload a .json template.")
            return None
        names = [t.name for t in saved]
        chosen = st.selectbox("Template", names, key=f"{key}_name")
        template = saved[names.index(chosen)]
    else:
        up = st.file_uploader("Template file", type=["json"], key=f"{key}_file")
        if up is None:
            return None
        try:
            template = tp.from_json(up.getvalue())
        except ValidationError as exc:
            st.error(f"This is not a valid cleaning template: {exc.errors()[0]['msg']}")
            return None
    st.caption(f"{len(template.steps)} step(s) · created {template.created_at}"
               + (f" from {template.source_file}" if template.source_file else "")
               + ("" if template.allow_row_deletion else " · never deletes rows"))
    with st.expander("Steps in this template"):
        for s in template.steps:
            st.markdown(f"- `{s.action}` on `{s.column or 'whole rows'}`: {s.issue}")
    return template


# --- Save ------------------------------------------------------------------------------------------------
with tab_save:
    recs = session_manager.get_recommendations()
    approved = [r for r in recs if r.decision == "approved"]
    if not approved:
        ui.empty_state("Approve some recommendations first (AI Recommendations or Plain-English Cleaning).")
    else:
        st.markdown(f"**{len(approved)}** approved step(s) will be saved. Mappings, formats and strategies are kept; "
                    "row-level details are not, so the template works on next month's file.")
        name = st.text_input("Template name", placeholder="e.g. Monthly HR export")
        desc = st.text_input("Description (optional)")
        overwrite = st.checkbox("Replace a saved template with the same name")
        template = None
        if name.strip():
            template = tp.from_recommendations(
                name.strip(), recs, desc, st.session_state.file_name,
                session_manager.get_key_columns() or [], st.session_state.get("allow_row_deletion", True))
        c1, c2 = st.columns(2)
        if c1.button("Save to this app", type="primary", disabled=template is None, width="stretch"):
            try:
                history.save_template(template, overwrite=overwrite)
                st.success(f"Saved template '{template.name}'.", icon=":material/check_circle:")
            except ValueError as exc:
                st.error(str(exc))
        c2.download_button("Download as .json", tp.to_json(template) if template else "", disabled=template is None,
                           file_name=f"{(name.strip() or 'template').replace(' ', '_')}.json", mime="application/json",
                           width="stretch")
        st.caption("Templates contain the category values used in mappings (for example department names) but no rows of data.")

    saved = _saved_templates()
    if saved:
        st.markdown("**Saved templates**")
        for t in saved:
            c1, c2 = st.columns([5, 1])
            c1.markdown(f"**{t.name}** · {len(t.steps)} steps · {t.created_at}" + (f"  \n{t.description}" if t.description else ""))
            if c2.button("Delete", key=f"del_{t.name}"):
                history.delete_template(t.name)
                st.rerun()

# --- Apply to the current dataset ------------------------------------------------------------------------
with tab_apply:
    if not session_manager.has_dataset():
        ui.empty_state("Load a dataset on the Home page first.")
    else:
        template = _pick_template("apply")
        if template is not None and st.button("Check template against this data", type="primary"):
            df = session_manager.get_original_df()
            file_id, sheet = st.session_state.file_id, st.session_state.sheet_name
            prof = loaders.profile(file_id, sheet, df)
            keys = [k for k in template.key_columns if k in df.columns] or suggest_key_columns(prof)
            issues = loaders.issues(file_id, sheet, tuple(keys), df)
            validated = recommendation_validator.validate_analysis(tp.to_analysis(template), df, issues,
                                                                   source="template", id_prefix="T")
            for rec in validated.accepted:
                rec.decision = "pending" if rec.needs_human_input else "approved"
            kept = [r for r in session_manager.get_recommendations() if r.source != "template"]
            st.session_state.recommendations = kept + validated.accepted
            st.session_state.allow_row_deletion = template.allow_row_deletion
            session_manager.clear_cleaning()
            st.success(f"{len(validated.accepted)} step(s) fit this data and were added (approved unless they need "
                       f"your input). {len(validated.rejected)} step(s) did not fit.", icon=":material/check_circle:")
            for label, reason in validated.rejected:
                st.caption(f"Skipped {label}: {reason}")
            st.page_link("app_pages/cleaning_workspace.py", label="Preview and apply in the Cleaning Workspace",
                         icon=":material/arrow_forward:")

# --- Batch -------------------------------------------------------------------------------------------------
with tab_batch:
    st.markdown("Apply one template to several files. Each file is profiled, checked against the template, cleaned, "
                "validated and exported to its own workbook. Steps that need a human decision are skipped and listed.")
    template = _pick_template("batch")
    files = st.file_uploader("Files to clean", type=[e.lstrip(".") for e in settings.SUPPORTED_EXTENSIONS],
                             accept_multiple_files=True, key="batch_files")
    sheet = st.text_input("Worksheet name for Excel files (blank = first sheet)", key="batch_sheet")
    if files and len(files) > settings.BATCH_MAX_FILES:
        st.warning(f"Only the first {settings.BATCH_MAX_FILES} files will be processed.")
    if st.button("Run batch", type="primary", disabled=not (template and files), icon=":material/play_arrow:"):
        payload = [(f.name, f.getvalue()) for f in files[: settings.BATCH_MAX_FILES]]
        progress = st.progress(0.0, text="Starting...")
        outcomes = []
        for n, item in enumerate(payload, start=1):
            progress.progress((n - 1) / len(payload), text=f"Cleaning {item[0]} ({n} of {len(payload)})...")
            outcome = pipeline.run_batch([item], template, sheet.strip() or None)[0]
            outcomes.append(outcome)
            if outcome.ok:
                try:
                    history.record_run(file_name=outcome.file_name, sheet_name=outcome.sheet_name, mode="batch",
                                       template_name=template.name, rows_before=outcome.rows_before,
                                       rows_after=outcome.rows_after, issues_detected=outcome.issues_detected,
                                       issues_remaining=outcome.issues_remaining, steps_applied=outcome.steps_applied,
                                       score_before=outcome.score_before, score_after=outcome.score_after)
                except Exception:
                    pass
        progress.progress(1.0, text="Done")
        st.session_state.batch_result = (pipeline.summary_frame(outcomes), pipeline.batch_zip(outcomes))
    if st.session_state.get("batch_result"):
        summary, zipped = st.session_state.batch_result
        ok = int((summary["Status"] == "Cleaned").sum())
        st.success(f"{ok} of {len(summary)} file(s) cleaned.", icon=":material/check_circle:")
        st.dataframe(summary, hide_index=True, width="stretch")
        st.download_button("Download all cleaned workbooks (.zip)", zipped, "cleaned_files.zip",
                           mime="application/zip", type="primary", icon=":material/folder_zip:")
