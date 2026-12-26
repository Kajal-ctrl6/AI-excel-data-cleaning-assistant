"""End-to-end smoke tests of the Streamlit app using Streamlit's AppTest.

These drive the real pages the way a user would (load a sample, plan, approve,
apply, export) and fail if any page raises an exception. They use the offline
planner and rule-based provider, so no API key or network is needed.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from config import settings

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample_files" / "employees_messy.xlsx"
PAGES = ["dashboard", "data_preview", "data_quality", "ai_recommendations", "nl_cleaning", "cleaning_workspace",
         "reports_export", "templates_batch"]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "HISTORY_DB_PATH", tmp_path / "history.db")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")  # always use the offline path in tests


def button(at: AppTest, label: str):
    matches = [b for b in at.button if b.label.startswith(label)]
    assert matches, f"No button starting with {label!r}; have {[b.label for b in at.button]}"
    return matches[0]


def start() -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    assert not at.exception
    return at


def load_sample(at: AppTest) -> AppTest:
    at.selectbox[0].set_value(SAMPLE).run()
    button(at, "Load sample").click().run()
    assert at.session_state.original_df is not None
    return at


@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens_without_data(page):
    at = start()
    at.switch_page(f"app_pages/{page}.py").run()
    assert not at.exception


def test_full_workflow_with_the_sample_file():
    at = load_sample(start())
    original_rows = len(at.session_state.original_df)
    for page in PAGES:
        at.switch_page(f"app_pages/{page}.py").run()
        assert not at.exception, page

    at.switch_page("app_pages/ai_recommendations.py").run()
    button(at, "Generate recommendations").click().run()
    assert at.session_state.recommendations
    button(at, "Approve all").click().run()

    at.switch_page("app_pages/cleaning_workspace.py").run()
    button(at, "Apply").click().run()
    assert not at.exception
    result = at.session_state.cleaning_result
    assert result is not None and len(result.df) < original_rows  # exact duplicates removed
    assert len(at.session_state.original_df) == original_rows  # the original is never touched

    at.switch_page("app_pages/reports_export.py").run()
    assert not at.exception and len(at.get("download_button")) >= 4

    at.switch_page("app_pages/dashboard.py").run()
    assert not at.exception and len(at.dataframe) >= 1  # the run appears in history


def test_plain_english_request_honours_do_not_delete():
    at = load_sample(start())
    at.switch_page("app_pages/nl_cleaning.py").run()
    button(at, "Use the example").click().run()
    button(at, "Plan the cleaning").click().run()
    assert not at.exception
    actions = {r.action for r in at.session_state.recommendations}
    assert "standardize_categories" in actions and "remove_exact_duplicates" not in actions
    button(at, "Approve all steps").click().run()
    button(at, "Apply approved steps").click().run()
    assert len(at.session_state.cleaning_result.df) == len(at.session_state.original_df)
