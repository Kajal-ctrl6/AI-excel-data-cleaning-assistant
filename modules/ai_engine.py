"""AI integration: build a compact context, ask a provider, return a validated plan.

Flow
----
1. ``build_context()`` turns the profile and detected issues into a small JSON
   document: statistics, a handful of example values per column, and the full
   value list only for small categorical columns. Personal data (names,
   emails, phones) is *shape-redacted* by default: "Asha Rao" -> "Aaaa Aaa",
   so the model can still see formatting problems but not identities.
2. A **provider** turns that context into an ``AIAnalysis`` (see schemas.py):
   * ``OpenAIProvider`` calls the OpenAI Responses API with a strict JSON
     schema, so the model cannot answer in any other shape.
   * ``RuleBasedProvider`` builds the same structure deterministically from the
     detected issues. It is used when no API key is set, and in tests.
   New providers (Anthropic, Azure, a local model) only need a ``name`` and an
   ``analyse(context, instructions)`` method.
3. Wide tables are sent in batches of columns and the answers merged.
4. ``recommendation_validator`` then checks every suggestion against the real
   data before the user sees it.

The AI never receives the whole dataset and never returns code.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import pandas as pd

from config import settings
from modules.data_profiler import DatasetProfile
from modules.issue_detector import Issue
from modules.schemas import (
    ACTION_DESCRIPTIONS,
    AIAnalysis,
    AIRecommendation,
    ColumnInsight,
    MappingPair,
)
from modules.type_inference import is_missing


class AIEngineError(Exception):
    """A problem talking to the AI provider, phrased for the user."""


# ---------------------------------------------------------------------------
# Context building (what the AI is allowed to see)
# ---------------------------------------------------------------------------

_PERSONAL_NAME = re.compile(
    r"name|email|e-mail|mail|phone|mobile|contact|address|pan\b|aadhaar|aadhar|ssn|passport|dob|birth",
    re.IGNORECASE,
)


def is_personal_column(name: str, sample: list[str]) -> bool:
    """Heuristic: column name suggests personal data, or most values look like emails/phones."""
    if _PERSONAL_NAME.search(name):
        return True
    if not sample:
        return False
    emailish = sum("@" in s for s in sample) / len(sample)
    phoneish = sum(bool(re.fullmatch(r"[+\d][\d\s()-]{7,}", s)) for s in sample) / len(sample)
    return emailish >= 0.5 or phoneish >= 0.5


def redact(value: str) -> str:
    """Keep the *shape* of a value, hide its content: 'Asha.Rao@x.com' -> 'Aaaa.Aaa@a.aaa'."""
    out = []
    for ch in value:
        if ch.isalpha():
            out.append("A" if ch.isupper() else "a")
        elif ch.isdigit():
            out.append("9")
        else:
            out.append(ch)
    return "".join(out)


def _clip(value: object) -> str:
    s = str(value)
    return s if len(s) <= settings.AI_MAX_VALUE_LENGTH else s[: settings.AI_MAX_VALUE_LENGTH] + "…"


def build_context(df: pd.DataFrame, profile: DatasetProfile, issues: list[Issue],
                  redact_personal: bool | None = None) -> dict:
    """The compact, privacy-aware JSON document sent to the AI."""
    redact_personal = settings.AI_REDACT_PERSONAL_DATA if redact_personal is None else redact_personal
    personal: set[str] = set()
    columns = []
    for c in profile.columns:
        col = df[c.name]
        present = col[~col.map(is_missing).astype(bool)]
        distinct = [str(v) for v in present.map(str).unique()[: settings.AI_SAMPLE_VALUES_PER_COLUMN]]
        is_pii = redact_personal and is_personal_column(c.name, distinct)
        if is_pii:
            personal.add(c.name)
        show = (lambda v: redact(_clip(v))) if is_pii else _clip
        entry = {
            "name": c.name,
            "inferred_type": c.type_label,
            "type_confidence": c.type_confidence,
            "rows": c.row_count,
            "missing": c.missing_count,
            "missing_pct": c.missing_pct,
            "distinct_values": c.unique_count,
            "examples": [show(v) for v in distinct],
        }
        if c.min is not None:
            entry["numeric_summary"] = {"min": c.min, "median": c.median, "max": c.max,
                                        "negatives": c.negative_count, "not_convertible": c.numeric_unparsed}
        if not is_pii and c.unique_count <= settings.AI_MAX_CATEGORY_VALUES and c.unique_count < c.non_null_count:
            counts = present.map(str).value_counts()
            entry["all_values_with_counts"] = {_clip(k): int(v) for k, v in counts.items()}
        if is_pii:
            entry["note"] = "Personal data: values are shape-redacted (letters→a/A, digits→9)."
        columns.append(entry)

    issue_list = []
    for i in issues:
        examples = [redact(e) for e in i.examples] if i.column in personal else i.examples
        item = {"id": i.id, "check": i.check, "column": i.column, "severity": i.severity,
                "title": i.title, "affected": i.affected_count, "suggested_action": i.suggested_action,
                "examples": examples[:6]}
        if "mapping" in i.details and i.column not in personal:
            item["rule_based_mapping"] = i.details["mapping"]
        if "order_by_pattern" in i.details:
            item["date_order_evidence"] = i.details["order_by_pattern"]
        issue_list.append(item)

    return {
        "dataset": {"rows": profile.row_count, "columns": profile.column_count,
                    "missing_cells": profile.missing_cells, "exact_duplicate_rows": profile.exact_duplicate_rows},
        "columns": columns,
        "detected_issues": issue_list,
        "redacted_columns": sorted(personal),
    }


def split_context(context: dict, max_columns: int | None = None) -> list[dict]:
    """Split a wide context into batches of columns (row-level issues go with the first batch)."""
    max_columns = max_columns or settings.AI_MAX_COLUMNS_PER_REQUEST
    cols = context["columns"]
    if len(cols) <= max_columns:
        return [context]
    batches = []
    for start in range(0, len(cols), max_columns):
        names = {c["name"] for c in cols[start:start + max_columns]}
        batch_issues = [i for i in context["detected_issues"]
                        if i["column"] in names or (i["column"] is None and start == 0)]
        batches.append({**context, "columns": cols[start:start + max_columns], "detected_issues": batch_issues,
                        "batch": f"columns {start + 1}-{start + len(names)} of {len(cols)}"})
    return batches


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a meticulous data-quality analyst inside a spreadsheet-cleaning app.
You receive a compact JSON profile of ONE table (statistics, a few example values, and
issues already found by deterministic rules). You never see the full data.

Your job:
1. Explain what each column most likely represents (columns list: one entry per column given).
2. Propose cleaning steps as structured recommendations, using ONLY these actions:
{actions}

Hard rules (a validator enforces them and discards anything that breaks them):
- Never invent data. Never propose filling missing values with zero, a mean, or a guess.
  For gaps use suggest_missing_value_action with a missing_strategy.
- Mappings (standardize_categories) may only use from_value strings that appear exactly in
  'all_values_with_counts' or 'examples'. Map variants onto an existing, well-formed value.
  Use your knowledge for synonyms and abbreviations the rules cannot see (e.g. 'HR' =
  'Human Resources', 'Bombay' = 'Mumbai'), with lower confidence and a clear reason.
  Put near-certain fixes (case/spacing) and judgement calls (synonyms, spelling) in
  SEPARATE recommendations so the user can approve them independently.
- Dates: set date_order only if 'date_order_evidence' proves it for every pattern; otherwise
  leave it null, set needs_human_input=true and ask the user. Never guess.
- Do not propose deleting anything except exact duplicate rows (remove_exact_duplicates).
  Possible duplicates and outliers are only flagged.
- Columns marked as redacted contain personal data shown as shapes (a/A/9); do not try to
  reconstruct them and do not map their values.
- confidence: 0.95+ only for mechanical fixes; 0.6-0.85 for judgement calls; below 0.6 say why.
- Set unused parameter fields to null. Reference related detected issue IDs.
- If the user gives instructions, follow them when they map onto the allowed actions, and add
  a warning for any instruction that cannot be done with these actions.
"""


def system_prompt() -> str:
    actions = "\n".join(f"  - {name}: {desc}" for name, desc in ACTION_DESCRIPTIONS.items())
    return SYSTEM_PROMPT.format(actions=actions)


def user_prompt(context: dict, instructions: str = "") -> str:
    text = "Table profile (JSON):\n" + json.dumps(context, ensure_ascii=False, default=str)
    if instructions.strip():
        text += "\n\nUser instructions:\n" + instructions.strip()[:2000]
    return text


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

class AIProvider(Protocol):
    name: str

    def analyse(self, context: dict, instructions: str = "") -> AIAnalysis: ...


class OpenAIProvider:
    """OpenAI Responses API with strict structured outputs (schema = ``AIAnalysis``)."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key or settings.OPENAI_API_KEY
        self.model = model or settings.OPENAI_MODEL
        self.name = f"OpenAI · {self.model}"
        if not self.api_key:
            raise AIEngineError("No OpenAI API key is configured. Add OPENAI_API_KEY to your .env file.")

    def analyse(self, context: dict, instructions: str = "") -> AIAnalysis:
        return self.call(system_prompt(), user_prompt(context, instructions), AIAnalysis)

    def call(self, system: str, user: str, schema: type):
        """One structured-output request; the answer must match ``schema`` (a Pydantic model)."""
        import openai  # imported here so the app runs without the package in offline mode

        client = openai.OpenAI(api_key=self.api_key, timeout=settings.OPENAI_TIMEOUT_SECONDS, max_retries=2)
        try:
            response = client.responses.parse(
                model=self.model,
                instructions=system,
                input=user,
                text_format=schema,
                store=False,  # do not keep the request on OpenAI's side for later retrieval
            )
        except openai.AuthenticationError as exc:
            raise AIEngineError("OpenAI rejected the API key. Check OPENAI_API_KEY in your .env file.") from exc
        except openai.RateLimitError as exc:
            raise AIEngineError("OpenAI rate limit or quota reached. Wait a minute or check your billing.") from exc
        except openai.NotFoundError as exc:
            raise AIEngineError(f"The model '{self.model}' is not available to your account. "
                                "Set OPENAI_MODEL in .env to a model you can use.") from exc
        except openai.APITimeoutError as exc:
            raise AIEngineError("The AI request timed out. Try again, or a smaller worksheet.") from exc
        except openai.APIConnectionError as exc:
            raise AIEngineError("Could not reach OpenAI. Check your internet connection.") from exc
        except openai.BadRequestError as exc:
            raise AIEngineError(f"OpenAI could not process the request: {exc.message}") from exc
        except openai.APIError as exc:
            raise AIEngineError(f"OpenAI returned an error: {exc}") from exc

        parsed = response.output_parsed
        if parsed is None:
            raise AIEngineError("The AI did not return a usable answer (it may have refused). Try again.")
        # Validate again ourselves: never trust that the SDK or model got it right.
        return schema.model_validate(parsed.model_dump())


class RuleBasedProvider:
    """Deterministic recommendations derived from the detected issues. No network, no AI."""

    name = "Rule-based (offline)"

    _CASE = {"Title": "title", "UPPER": "upper", "lower": "lower"}

    def analyse(self, context: dict, instructions: str = "") -> AIAnalysis:
        recs: list[AIRecommendation] = []
        by_col: dict[tuple, list[dict]] = {}
        for issue in context["detected_issues"]:
            by_col.setdefault((issue["column"], issue["check"]), []).append(issue)

        def rec(column, issue_name, ids, action, reason, confidence, approval=True, human=False,
                question=None, **params) -> None:
            base = dict(mapping=None, case_style=None, date_format=None, date_order=None,
                        missing_strategy=None, validation_rule=None, allowed_values=None)
            base.update(params)
            recs.append(AIRecommendation(column=column, issue=issue_name, related_issue_ids=ids, action=action,
                                         reason=reason, confidence=confidence, requires_approval=approval,
                                         needs_human_input=human, question_for_user=question, **base))

        columns = [c["name"] for c in context["columns"]] + [None]
        for col in columns:
            get = lambda check: by_col.get((col, check), [])  # noqa: E731
            ws = get("leading_trailing_spaces") + get("repeated_spaces")
            if ws:
                rec(col, "Extra spaces", [i["id"] for i in ws], "trim_whitespace",
                    "Stray spaces make identical values look different. Trimming never changes meaning.", 0.99,
                    approval=False)
            for i in get("inconsistent_capitalisation"):
                style = self._CASE.get(_dominant_case(i), "title")
                rec(col, "Inconsistent capitalisation", [i["id"]], "standardize_case",
                    f"Most values already use {style} case.", 0.8, case_style=style)
            for i in get("category_variants") + get("inconsistent_booleans"):
                for tier, pairs in _mapping_tiers(i).items():
                    if not pairs:
                        continue
                    sure = tier == "high"
                    rec(col, "Inconsistent categories" if sure else "Possible category variants (check)",
                        [i["id"]], "standardize_categories",
                        "These values differ only by case, spacing or punctuation." if sure else
                        "These look like spelling variants or abbreviations of the same category; please check.",
                        0.95 if sure else 0.7, mapping=[MappingPair(from_value=k, to_value=v) for k, v in pairs])
            date_issues = get("mixed_date_formats") + get("ambiguous_dates")
            if date_issues:
                evidence = next((i.get("date_order_evidence") for i in date_issues if i.get("date_order_evidence")), {})
                orders = set((evidence or {}).values())
                ambiguous = bool(get("ambiguous_dates")) or "unknown" in orders or "conflict" in orders
                rec(col, "Mixed or ambiguous date formats", [i["id"] for i in date_issues], "standardize_date",
                    "One date format makes sorting, filtering and Excel date handling reliable.",
                    0.75 if ambiguous else 0.9, human=ambiguous,
                    question="Are dates like 05/04/2023 day-first (5 April) or month-first (4 May)?" if ambiguous else None,
                    date_format="YYYY-MM-DD")
            num = get("formatted_numbers") + get("numbers_stored_as_text")
            if num:
                rec(col, "Numbers stored as text", [i["id"] for i in num], "convert_to_numeric",
                    "Currency symbols and separators stop the column being used in calculations. "
                    "Conversion is exact; values that cannot be converted are left unchanged.", 0.9)
            for check, rule, name in (("invalid_dates", "valid_date", "Invalid dates"),
                                      ("impossible_dates", "valid_date", "Implausible dates"),
                                      ("conflicting_date_order", "valid_date", "Conflicting date order"),
                                      ("invalid_numbers", "is_number", "Non-numeric values"),
                                      ("unexpected_negatives", "non_negative", "Unexpected negative values"),
                                      ("invalid_emails", "email", "Invalid emails"),
                                      ("mixed_types", "consistent_type", "Mixed value types")):
                for i in get(check):
                    rec(col, name, [i["id"]], "validate_column_values",
                        "The correct values are unknown, so these are flagged for a person to review.", 0.85,
                        human=True, question="Review the flagged values and correct them at the source if needed.",
                        validation_rule=rule)
            for i in get("outliers"):
                rec(col, "Extreme values", [i["id"]], "flag_outliers",
                    "Values far outside the usual range are often typos; flagging changes nothing.", 0.75)
            for i in get("missing_values"):
                rec(col, "Missing values", [i["id"]], "suggest_missing_value_action",
                    "Missing values are flagged so they can be completed from the source; nothing is invented.",
                    0.8, human=True, question="Can these values be looked up, or should they stay blank?",
                    missing_strategy="flag_for_review")
            for i in get("exact_duplicate_rows"):
                rec(None, "Exact duplicate rows", [i["id"]], "remove_exact_duplicates",
                    "These rows are identical copies; keeping the first copy loses no information.", 0.95)
            dup = get("duplicate_key_values") + get("possible_duplicates")
            if dup:
                rec(col, "Possible duplicate records", [i["id"] for i in dup], "flag_possible_duplicate",
                    "Similar records may be the same entity entered twice; a person should decide which to keep.",
                    0.8, human=True, question="Which copy of each possible duplicate is correct?")

        insights = [ColumnInsight(column=c["name"], meaning="Not available in offline mode (add an API key for AI column understanding).",
                                  semantic_type=c["inferred_type"], expected_data_type=_expected_type(c),
                                  inferred_type_is_appropriate=c["inferred_type"] not in ("Mixed",), notes="")
                    for c in context["columns"]]
        warnings = []
        if instructions.strip():
            warnings.append("Offline mode cannot read free-text instructions; add an API key to use them.")
        return AIAnalysis(dataset_description=f"Table with {context['dataset']['rows']:,} rows and "
                                              f"{context['dataset']['columns']} columns (offline analysis).",
                          columns=insights, recommendations=recs, warnings=warnings)


def _dominant_case(issue: dict) -> str:
    match = re.search(r"usual (\w+) case", issue.get("title", ""))
    return match.group(1) if match else "Title"


def _mapping_tiers(issue: dict) -> dict[str, list[tuple[str, str]]]:
    mapping = issue.get("rule_based_mapping") or {}
    conf = issue.get("rule_based_confidence") or {}
    tiers: dict[str, list[tuple[str, str]]] = {"high": [], "review": []}
    for k, v in mapping.items():
        tiers["high" if conf.get(k, 0.95) >= 0.9 else "review"].append((k, v))
    return tiers


def _expected_type(c: dict) -> str:
    return {"Number": "number", "Number (formatted as text)": "currency", "Date": "date",
            "Boolean": "boolean"}.get(c["inferred_type"], "text")


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

@dataclass
class AIRun:
    """Everything about one AI run, kept for transparency and the audit trail."""

    provider: str
    analysis: AIAnalysis
    context: dict
    instructions: str
    batches: int
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


def get_provider(prefer_ai: bool = True) -> AIProvider:
    """OpenAI when a key is configured (and wanted), otherwise the offline provider."""
    if prefer_ai and settings.ai_enabled():
        return OpenAIProvider()
    return RuleBasedProvider()


def run_analysis(df: pd.DataFrame, profile: DatasetProfile, issues: list[Issue], provider: AIProvider,
                 instructions: str = "", redact_personal: bool | None = None) -> AIRun:
    """Build the context, call the provider (in batches if needed) and merge the answers."""
    context = build_context(df, profile, issues, redact_personal)
    # The offline provider needs each variant's confidence to split mappings into tiers.
    conf_by_id = {i.id: i.details.get("confidence") for i in issues if isinstance(i.details.get("confidence"), dict)}
    for item in context["detected_issues"]:
        if item["id"] in conf_by_id:
            item["rule_based_confidence"] = conf_by_id[item["id"]]

    batches = split_context(context)
    results = [provider.analyse(b, instructions) for b in batches]
    merged = AIAnalysis(
        dataset_description=results[0].dataset_description,
        columns=[c for r in results for c in r.columns],
        recommendations=[x for r in results for x in r.recommendations],
        warnings=list(dict.fromkeys(w for r in results for w in r.warnings)),
    )
    return AIRun(provider=provider.name, analysis=merged, context=context, instructions=instructions,
                 batches=len(batches))
