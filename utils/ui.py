"""Shared look-and-feel: styling, page headers, metric cards and empty states.

Every page calls ``apply_styles()`` and ``page_header()`` so the app looks
consistent. Keeping visual code here means pages stay focused on logic.
"""

from __future__ import annotations

import html

import pandas as pd
import streamlit as st

_CSS = """
<style>
/* Tighter, centred content area */
.block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1280px;}

/* Page header */
.eca-header h1 {font-size: 1.75rem; font-weight: 700; margin: 0 0 .25rem 0; letter-spacing: -0.01em;}
.eca-header p {color: #475569; margin: 0 0 1.25rem 0; font-size: 0.98rem;}
.eca-eyebrow {text-transform: uppercase; font-size: .72rem; font-weight: 700;
              letter-spacing: .08em; color: #4F46E5; margin-bottom: .25rem;}

/* Metric cards */
.eca-card {background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px;
           padding: 1rem 1.1rem; height: 100%; box-shadow: 0 1px 2px rgba(15,23,42,.04);}
.eca-card .label {font-size: .78rem; color: #64748B; font-weight: 600;
                  text-transform: uppercase; letter-spacing: .04em;}
.eca-card .value {font-size: 1.45rem; font-weight: 700; color: #0F172A; margin-top: .2rem;
                  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;}
.eca-card .hint {font-size: .8rem; color: #94A3B8; margin-top: .15rem;}

/* Feature tiles on the home page */
.eca-feature {background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 12px;
              padding: 1rem 1.1rem; height: 100%;}
.eca-feature h4 {margin: 0 0 .35rem 0; font-size: 1rem;}
.eca-feature p {margin: 0; color: #475569; font-size: .88rem;}
.eca-badge {display: inline-block; font-size: .68rem; font-weight: 700; padding: .1rem .45rem;
            border-radius: 999px; margin-left: .35rem; vertical-align: middle;}
.eca-badge.live {background: #DCFCE7; color: #166534;}
.eca-badge.soon {background: #E0E7FF; color: #3730A3;}

/* Empty state */
.eca-empty {border: 1px dashed #CBD5E1; border-radius: 12px; padding: 2rem; text-align: center;
            color: #475569; background: #F8FAFC;}

/* Hide Streamlit's default footer */
footer {visibility: hidden;}
</style>
"""


def apply_styles() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "", eyebrow: str = "") -> None:
    eyebrow_html = f'<div class="eca-eyebrow">{html.escape(eyebrow)}</div>' if eyebrow else ""
    st.markdown(
        f'<div class="eca-header">{eyebrow_html}<h1>{html.escape(title)}</h1>'
        f"<p>{html.escape(subtitle)}</p></div>",
        unsafe_allow_html=True,
    )


def metric_card(label: str, value: str, hint: str = "") -> None:
    hint_html = f'<div class="hint">{html.escape(hint)}</div>' if hint else ""
    st.markdown(
        f'<div class="eca-card"><div class="label">{html.escape(label)}</div>'
        f'<div class="value" title="{html.escape(value)}">{html.escape(value)}</div>{hint_html}</div>',
        unsafe_allow_html=True,
    )


def metric_row(items: list[tuple[str, str, str]]) -> None:
    """Render (label, value, hint) tuples as a row of equal-width cards."""
    for col, (label, value, hint) in zip(st.columns(len(items)), items):
        with col:
            metric_card(label, value, hint)


def feature_tile(title: str, body: str, live: bool) -> None:
    badge = '<span class="eca-badge live">Live</span>' if live else '<span class="eca-badge soon">Coming</span>'
    st.markdown(
        f'<div class="eca-feature"><h4>{html.escape(title)}{badge}</h4><p>{html.escape(body)}</p></div>',
        unsafe_allow_html=True,
    )


def empty_state(message: str) -> None:
    st.markdown(f'<div class="eca-empty">{html.escape(message)}</div>', unsafe_allow_html=True)


def to_display_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Make a DataFrame safe for ``st.dataframe`` without changing the stored data.

    Columns of mixed Python types (common in messy Excel files) cannot be
    converted to Arrow, so we show them as text. NaN stays visibly empty.
    """
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object:
            out[col] = out[col].map(lambda v: None if v is None or (isinstance(v, float) and pd.isna(v)) else str(v))
    return out
