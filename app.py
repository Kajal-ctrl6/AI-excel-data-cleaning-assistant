"""Entry point: `streamlit run app.py`.

This file only sets up the page, shared styling, session state and the
sidebar navigation. Each page lives in `app_pages/` and all real logic lives
in `modules/` (pure Python) and `utils/` (Streamlit glue).
"""

import os

import streamlit as st


def _secrets_to_env() -> None:
    """On Streamlit Community Cloud keys live in st.secrets; settings.py reads environment variables.

    Copy plain top-level secrets into the environment (without overwriting real
    environment variables) before settings are imported. Locally, with no
    secrets.toml, this does nothing.
    """
    try:
        items = dict(st.secrets)
    except Exception:  # no secrets file: the normal local case
        return
    for key, value in items.items():
        if isinstance(value, (str, int, float, bool)) and key not in os.environ:
            os.environ[key] = str(value)


_secrets_to_env()

from config import settings  # noqa: E402  (must come after the secrets bridge)
from utils import session_manager, ui  # noqa: E402
from utils.helpers import format_int  # noqa: E402

st.set_page_config(
    page_title=settings.APP_NAME,
    page_icon=":material/cleaning_services:",
    layout="wide",
    initial_sidebar_state="expanded",
)

session_manager.init_session()
ui.apply_styles()

pages = {
    "Workspace": [
        st.Page("app_pages/dashboard.py", title="Home", icon=":material/home:", default=True),
        st.Page("app_pages/data_preview.py", title="Data Preview", icon=":material/table_view:"),
    ],
    "Analyse & clean": [
        st.Page("app_pages/data_quality.py", title="Data Quality", icon=":material/troubleshoot:"),
        st.Page("app_pages/ai_recommendations.py", title="AI Recommendations", icon=":material/auto_awesome:"),
        st.Page("app_pages/nl_cleaning.py", title="Plain-English Cleaning", icon=":material/chat:"),
        st.Page("app_pages/cleaning_workspace.py", title="Cleaning Workspace", icon=":material/build:"),
    ],
    "Deliver": [
        st.Page("app_pages/reports_export.py", title="Reports & Export", icon=":material/download:"),
        st.Page("app_pages/templates_batch.py", title="Templates & Batch", icon=":material/bolt:"),
    ],
}
navigation = st.navigation(pages)

with st.sidebar:
    st.markdown(f"**{settings.APP_NAME}**")
    st.caption(f"Version {settings.APP_VERSION}")
    st.divider()
    if session_manager.has_dataset():
        df = session_manager.get_working_df()
        st.markdown("**Current dataset**")
        st.caption(st.session_state.file_name)
        if st.session_state.sheet_name:
            st.caption(f"Sheet: {st.session_state.sheet_name}")
        st.caption(f"{format_int(len(df))} rows · {format_int(df.shape[1])} columns")
        if st.button("Clear dataset", icon=":material/delete:", width="stretch"):
            session_manager.clear_dataset()
            st.rerun()
    else:
        st.caption("No dataset loaded yet. Upload one on the Home page.")

navigation.run()
