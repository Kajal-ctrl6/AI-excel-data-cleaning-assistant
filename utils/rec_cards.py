"""Reusable review card for one recommendation (used by the AI and plain-English pages)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from modules.schemas import ACTION_DESCRIPTIONS, SOURCE_LABELS, Recommendation

DECISION_LABELS = {"pending": "Pending", "approved": "Approve", "rejected": "Reject"}
LABEL_TO_DECISION = {v: k for k, v in DECISION_LABELS.items()}


def date_blocked(rec: Recommendation) -> bool:
    """Ambiguous dates cannot be converted until the user picks day-first or month-first."""
    return rec.action == "standardize_date" and rec.needs_human_input and rec.date_order is None


def set_decision(recs: list[Recommendation], prefix: str, decision: str, only_confident: bool = False) -> None:
    """Bulk-set decisions (use as a button on_click callback)."""
    for r in recs:
        if only_confident and (r.confidence < 0.9 or r.needs_human_input):
            continue
        r.decision = decision
        st.session_state[f"{prefix}_{r.id}_decision"] = DECISION_LABELS[decision]


def render_card(rec: Recommendation, prefix: str) -> None:
    """Show one recommendation with its decision control and editable parameters.

    Widget values are written straight back onto ``rec``, so the decision and any
    edits survive page changes (the list lives in session state).
    """
    k = f"{prefix}_{rec.id}"
    with st.container(border=True):
        head, decide = st.columns([4, 2], vertical_alignment="center")
        with head:
            badge = SOURCE_LABELS[rec.source]
            st.markdown(f"**{rec.id} · {rec.issue}**  \n"
                        f"`{rec.column or 'whole rows'}` · `{rec.action}` · {badge} · "
                        f"confidence **{rec.confidence:.0%}** · {rec.affected_rows:,} row(s)")
        with decide:
            if f"{k}_decision" not in st.session_state:  # first render: start from the stored decision
                st.session_state[f"{k}_decision"] = DECISION_LABELS[rec.decision]
            choice = st.segmented_control("Decision", ["Pending", "Approve", "Reject"], key=f"{k}_decision",
                                          label_visibility="collapsed")
            rec.decision = LABEL_TO_DECISION.get(choice or "Pending", "pending")

        st.markdown(rec.reason)
        st.caption(ACTION_DESCRIPTIONS[rec.action])

        # Editable parameters
        if rec.action == "standardize_categories":
            base_key = f"{k}_base_mapping"
            base = st.session_state.setdefault(base_key, dict(rec.mapping))
            edited = st.data_editor(
                pd.DataFrame({"Apply": True, "Current value": list(base), "Proposed value": list(base.values())}),
                key=f"{k}_mapping", hide_index=True, width="stretch", disabled=["Current value"],
                column_config={"Apply": st.column_config.CheckboxColumn(width="small")},
            )
            rec.mapping = {row["Current value"]: str(row["Proposed value"]).strip()
                           for _, row in edited.iterrows() if row["Apply"] and str(row["Proposed value"]).strip()}
        elif rec.action == "standardize_case":
            styles = ["title", "upper", "lower", "sentence"]
            rec.case_style = st.selectbox("Case style", styles, index=styles.index(rec.case_style or "title"),
                                          key=f"{k}_case")
        elif rec.action == "standardize_date":
            formats = ["YYYY-MM-DD", "DD-MM-YYYY", "MM/DD/YYYY", "DD/MM/YYYY", "DD-Mon-YYYY"]
            c1, c2 = st.columns(2)
            rec.date_format = c1.selectbox("Output format", formats, index=formats.index(rec.date_format or "YYYY-MM-DD"),
                                           key=f"{k}_fmt")
            if rec.needs_human_input:
                orders = ["Not decided", "day_first", "month_first"]
                picked = c2.selectbox("Ambiguous dates are…", orders,
                                      index=orders.index(rec.date_order) if rec.date_order else 0,
                                      format_func=lambda o: {"day_first": "Day first (05/04 = 5 April)",
                                                             "month_first": "Month first (05/04 = 4 May)"}.get(o, o),
                                      key=f"{k}_order")
                rec.date_order = None if picked == "Not decided" else picked
        elif rec.action == "suggest_missing_value_action":
            strategies = ["flag_for_review", "leave_blank", "mark_as_unknown", "look_up_from_source"]
            rec.missing_strategy = st.selectbox(
                "How to treat the gaps", strategies, index=strategies.index(rec.missing_strategy or "flag_for_review"),
                format_func=lambda s: {"flag_for_review": "Flag them for review (adds a flag column)",
                                       "leave_blank": "Leave them blank",
                                       "mark_as_unknown": "Write 'Unknown' in text columns",
                                       "look_up_from_source": "I will look them up (flag only)"}[s],
                key=f"{k}_missing")

        if rec.examples:
            st.markdown("**Preview:** " + " · ".join(f"`{e}`" for e in rec.examples[:5]))
        if rec.question_for_user and rec.needs_human_input:
            st.info(rec.question_for_user, icon=":material/help:")
        if date_blocked(rec) and rec.decision == "approved":
            st.error("Choose day-first or month-first above: ambiguous dates are never converted on a guess.",
                     icon=":material/error:")
        for note in rec.validation_notes:
            st.caption(f"Validator: {note}")
