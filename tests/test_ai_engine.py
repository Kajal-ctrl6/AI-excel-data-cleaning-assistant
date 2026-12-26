"""Tests for modules/ai_engine.py. No network: the OpenAI client is replaced by a fake."""

import json
import types

import pandas as pd
import pytest

from config import settings
from modules import ai_engine as ae
from modules.data_profiler import profile_dataset
from modules.issue_detector import detect_issues
from modules.schemas import AIAnalysis


@pytest.fixture
def df():
    return pd.DataFrame({
        "Emp_Name": ["Asha Rao", "Ravi Kumar", "Meera Iyer", "Asha Rao", "John Doe"] * 4,
        "Email": ["asha@example.com", "ravi@example", "meera@example.com", "asha@example.com", "j@example.com"] * 4,
        "Dept": ["Finance", "FINANCE", "HR", "Human Resources", "Finance"] * 4,
        "Salary": ["₹50,000", "45000", "52000", "TBD", "61000"] * 4,
    })


def _ctx(df, **kw):
    prof = profile_dataset(df)
    return ae.build_context(df, prof, detect_issues(df, profile=prof), **kw)


def test_redact_keeps_shape_only():
    assert ae.redact("Asha.Rao07@x.com") == "Aaaa.Aaa99@a.aaa"
    assert ae.redact("Asha Rao 42") == "Aaaa Aaa 99"


def test_personal_columns_are_redacted_everywhere(df):
    ctx = _ctx(df, redact_personal=True)
    assert set(ctx["redacted_columns"]) == {"Emp_Name", "Email"}
    blob = json.dumps(ctx)
    for secret in ("Asha", "Ravi", "asha@example.com", "@example"):
        assert secret not in blob, secret
    name_col = next(c for c in ctx["columns"] if c["name"] == "Emp_Name")
    assert "all_values_with_counts" not in name_col


def test_redaction_can_be_switched_off(df):
    ctx = _ctx(df, redact_personal=False)
    assert ctx["redacted_columns"] == []
    assert "Asha Rao" in json.dumps(ctx)


def test_context_is_compact_and_never_the_full_table(monkeypatch):
    monkeypatch.setattr(settings, "AI_SAMPLE_VALUES_PER_COLUMN", 5)
    big = pd.DataFrame({"Code": [f"C{i:05d}" for i in range(5000)], "Region": ["North", "South"] * 2500})
    ctx = _ctx(big)
    code = next(c for c in ctx["columns"] if c["name"] == "Code")
    assert len(code["examples"]) == 5 and "all_values_with_counts" not in code
    region = next(c for c in ctx["columns"] if c["name"] == "Region")
    assert region["all_values_with_counts"] == {"North": 2500, "South": 2500}
    assert len(json.dumps(ctx)) < 5000


def test_split_context_batches_columns():
    wide = pd.DataFrame({f"c{i}": ["a", "b", " a"] for i in range(45)})
    batches = ae.split_context(_ctx(wide), max_columns=20)
    assert [len(b["columns"]) for b in batches] == [20, 20, 5]
    for b in batches:
        names = {c["name"] for c in b["columns"]}
        assert all(i["column"] in names or i["column"] is None for i in b["detected_issues"])


def test_prompt_lists_only_predefined_actions():
    prompt = ae.system_prompt()
    for action in ("trim_whitespace", "standardize_categories", "flag_outliers"):
        assert action in prompt
    assert "Never invent data" in prompt


def test_rule_based_provider_returns_valid_analysis(df):
    prof = profile_dataset(df)
    issues = detect_issues(df, profile=prof)
    run = ae.run_analysis(df, prof, issues, ae.RuleBasedProvider())
    assert isinstance(run.analysis, AIAnalysis)
    actions = {r.action for r in run.analysis.recommendations}
    assert {"standardize_categories", "convert_to_numeric", "validate_column_values"} <= actions
    assert len(run.analysis.columns) == 4


def test_get_provider_without_key_is_offline(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    assert isinstance(ae.get_provider(), ae.RuleBasedProvider)
    with pytest.raises(ae.AIEngineError, match="No OpenAI API key"):
        ae.OpenAIProvider()


def _fake_openai(monkeypatch, parsed=None, raise_exc=None):
    import openai

    calls = {}

    class FakeResponses:
        def parse(self, **kwargs):
            calls.update(kwargs)
            if raise_exc:
                raise raise_exc
            return types.SimpleNamespace(output_parsed=parsed)

    class FakeClient:
        def __init__(self, **kwargs):
            self.responses = FakeResponses()

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    return calls


def test_openai_provider_uses_strict_schema(monkeypatch, df):
    answer = AIAnalysis(dataset_description="Employees", columns=[], recommendations=[], warnings=[])
    calls = _fake_openai(monkeypatch, parsed=answer)
    provider = ae.OpenAIProvider(api_key="test-key", model="test-model")
    result = provider.analyse(_ctx(df), "Use DD-MM-YYYY")
    assert result.dataset_description == "Employees"
    assert calls["text_format"] is AIAnalysis and calls["model"] == "test-model" and calls["store"] is False
    assert "Use DD-MM-YYYY" in calls["input"]


def test_openai_refusal_is_a_friendly_error(monkeypatch, df):
    _fake_openai(monkeypatch, parsed=None)
    with pytest.raises(ae.AIEngineError, match="usable answer"):
        ae.OpenAIProvider(api_key="k").analyse(_ctx(df))


def test_openai_connection_error_is_friendly(monkeypatch, df):
    import httpx2 as httpx  # the HTTP library bundled with this openai version
    import openai

    exc = openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.com"))
    _fake_openai(monkeypatch, raise_exc=exc)
    with pytest.raises(ae.AIEngineError, match="internet"):
        ae.OpenAIProvider(api_key="k").analyse(_ctx(df))


def test_offline_provider_setting_wins_over_a_key(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "offline")
    assert isinstance(ae.get_provider(), ae.RuleBasedProvider)
