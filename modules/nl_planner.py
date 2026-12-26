"""Natural-language cleaning: translate a plain-English request into supported operations.

Example request:

    "Clean this employee dataset. Standardize department names, remove exact
     duplicate records, convert joining dates to DD-MM-YYYY format, and flag
     missing salary values. Do not delete any records."

Two planners produce the same ``NLPlan`` structure (see schemas.py):

* ``plan_with_ai``: the LLM reads the request plus the compact data profile and
  returns operations from the fixed action list (strict JSON schema).
* ``plan_offline``: a transparent keyword parser that needs no API key. It
  recognises common phrasings, finds the columns mentioned (fuzzy matching on
  column names) and reuses the rule-based findings for mappings.

Either way the plan is only a *proposal*. It goes through the same validator
as every other recommendation, is shown to the user, and nothing runs until
the user approves. Requests that no supported operation can do (e.g. "fill
missing salaries with the average") are listed as unsupported, never improvised.
"""

from __future__ import annotations

import json
import re

from rapidfuzz import fuzz

from modules.ai_engine import OpenAIProvider, system_prompt
from modules.issue_detector import Issue
from modules.schemas import AIAnalysis, AIRecommendation, MappingPair, NLPlan

DATE_FORMAT_PATTERNS = {
    "YYYY-MM-DD": r"yyyy-mm-dd|iso",
    "DD-MM-YYYY": r"dd-mm-yyyy",
    "MM/DD/YYYY": r"mm/dd/yyyy",
    "DD/MM/YYYY": r"dd/mm/yyyy",
    "DD-Mon-YYYY": r"dd-mon-yyyy|dd-mmm-yyyy",
}
_NO_DELETE = re.compile(r"\b(do not|don't|dont|never|without)\s+(delete|remov|drop)\w*|\bkeep (all|every)\b|\bno (deletion|deleting|removal)",
                        re.IGNORECASE)
_PREAMBLE = re.compile(r"(please\s+)?(clean|tidy|fix|prepare)( up)?( this| the| my)?( \w+)?\s*(dataset|data|file|sheet|table|spreadsheet|list)\.?")
_STOP = {"the", "a", "an", "of", "in", "to", "and", "all", "values", "value", "column", "columns", "field", "fields",
         "records", "record", "rows", "row", "data", "dataset", "this", "that", "any", "with", "for", "format", "names"}


# ---------------------------------------------------------------------------
# AI planner
# ---------------------------------------------------------------------------

NL_SYSTEM_SUFFIX = """
You are now translating ONE plain-English cleaning request into an NLPlan.
- operations: only steps the user asked for (not every possible fix), using the allowed actions.
- forbid_row_deletion: true if the user says not to delete/remove records; then never include
  remove_exact_duplicates.
- unsupported_requests: anything the allowed actions cannot do, with the reason (e.g. filling
  missing values with an average invents data).
- clarifications: questions that must be answered first (e.g. ambiguous day/month order).
"""


def plan_with_ai(request: str, context: dict, provider: OpenAIProvider) -> NLPlan:
    user = ("Table profile (JSON):\n" + json.dumps(context, ensure_ascii=False, default=str) +
            "\n\nCleaning request:\n" + request.strip()[:2000])
    plan = provider.call(system_prompt() + NL_SYSTEM_SUFFIX, user, NLPlan)
    if plan.forbid_row_deletion:
        plan.operations = [op for op in plan.operations if op.action != "remove_exact_duplicates"]
    return plan


# ---------------------------------------------------------------------------
# Offline planner
# ---------------------------------------------------------------------------

def _words(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = []
    for w in words:  # crude singular form: salaries -> salary, dates -> date
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


def _col_tokens(column: str) -> list[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", column)
    return [t for t in _words(spaced) if t not in _STOP and len(t) >= 2]


def match_columns(clause: str, columns: list[str]) -> list[str]:
    """Columns mentioned in a clause, by fuzzy-matching column-name words.

    'department names' -> Department, 'joining dates' -> Joining_Date, 'salary' -> Annual_Salary.
    A word shared by several columns (e.g. 'employee') only counts if it is the best evidence.
    """
    words = [w for w in _words(clause) if w not in _STOP]
    token_owners: dict[str, int] = {}
    tokens = {c: _col_tokens(c) for c in columns}
    for toks in tokens.values():
        for t in set(toks):
            token_owners[t] = token_owners.get(t, 0) + 1

    scored = []
    for col, toks in tokens.items():
        if not toks:
            continue
        hits = [t for t in toks if any(fuzz.ratio(t, w) >= 85 or (min(len(t), len(w)) >= 4 and (t.startswith(w) or w.startswith(t)))
                                        for w in words)]
        if not hits:
            continue
        distinctive = [t for t in hits if token_owners[t] == 1]
        score = len(hits) / len(toks) + (1 if distinctive else 0)
        scored.append((score, col))
    if not scored:
        return []
    best = max(s for s, _ in scored)
    return [c for s, c in scored if s == best and best >= 1.0 or (s == best and len(scored) == 1)]


def _split_clauses(request: str) -> list[str]:
    parts = re.split(r"[.;\n]+|,\s*(?:and\s+)?|\s+and\s+(?=(?:also\s+)?(?:remove|delete|drop|convert|flag|standardi|normali|"
                     r"trim|fix|clean|validate|check|mark|change|format|make|leave|fill|replace|identify|find)\w*)",
                     request, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p and p.strip()]


def _op(column, issue, action, reason, confidence=0.85, ids=None, human=False, question=None, **params) -> AIRecommendation:
    base = dict(mapping=None, case_style=None, date_format=None, date_order=None, missing_strategy=None,
                validation_rule=None, allowed_values=None)
    base.update(params)
    return AIRecommendation(column=column, issue=issue, related_issue_ids=ids or [], action=action, reason=reason,
                            confidence=confidence, requires_approval=True, needs_human_input=human,
                            question_for_user=question, **base)


def plan_offline(request: str, columns: list[str], issues: list[Issue]) -> NLPlan:
    """Keyword-based translation of a request into operations. Deterministic and explainable."""
    ops: list[AIRecommendation] = []
    unsupported: list[str] = []
    clarifications: list[str] = []
    understood: list[str] = []
    forbid = bool(_NO_DELETE.search(request))
    # A date-order answer may sit in its own clause ("..., they are day first"), so read it from the whole request.
    low_all = request.lower()
    request_order = ("day_first" if re.search(r"day[- ]first", low_all)
                     else "month_first" if re.search(r"month[- ]first", low_all) else None)
    nothing_to_do: list[str] = []
    by_col = {}
    for i in issues:
        by_col.setdefault((i.column, i.check), []).append(i)

    def issue_ids(col, *checks):
        return [i.id for c in checks for i in by_col.get((col, c), [])]

    def cols_with(*checks):
        return [c for c in columns if any((c, ch) in by_col for ch in checks)]

    for clause in _split_clauses(request):
        low = clause.lower()
        if _PREAMBLE.fullmatch(low):
            continue  # "Clean this employee dataset" sets the scene; the steps follow
        if _NO_DELETE.search(clause):
            understood.append("Do not delete any records")
            continue
        cols = match_columns(clause, columns)
        before = len(ops)

        if re.search(r"\b(fill|impute|replace)\b.*\b(missing|blank|empty|null|gap)", low) and \
                re.search(r"\b(0|zero|mean|average|median|mode|previous|guess)", low):
            unsupported.append(f"“{clause}”: filling gaps with a made-up value is not supported, because it invents "
                               "data. Missing values can be flagged, left blank or marked 'Unknown'.")
            continue
        if "duplicate" in low:
            if re.search(r"\b(remove|delete|drop|eliminate|dedupe)", low):
                if forbid:
                    unsupported.append(f"“{clause}”: skipped because you also asked not to delete any records. "
                                       "Exact duplicates will be flagged instead.")
                    ops.append(_op(None, "Exact duplicate rows", "flag_possible_duplicate",
                                   "Flagged instead of removed, as you asked not to delete records.",
                                   ids=issue_ids(None, "exact_duplicate_rows", "possible_duplicates")))
                else:
                    ops.append(_op(None, "Exact duplicate rows", "remove_exact_duplicates",
                                   "You asked to remove exact duplicates; the first copy of each is kept.", 0.95,
                                   ids=issue_ids(None, "exact_duplicate_rows")))
            else:
                ops.append(_op(cols[0] if cols else None, "Possible duplicates", "flag_possible_duplicate",
                               "You asked to identify duplicates; they are flagged, not deleted.",
                               ids=issue_ids(None, "possible_duplicates") + [i for c in cols for i in issue_ids(c, "duplicate_key_values")]))
        if re.search(r"\bdates?\b|\bdd|\byyyy|\bformat\b.*\bdate", low) or any(re.search(p, low) for p in DATE_FORMAT_PATTERNS.values()):
            fmt = next((f for f, p in DATE_FORMAT_PATTERNS.items() if re.search(p, low)), "YYYY-MM-DD")
            order = request_order
            targets = cols or cols_with("mixed_date_formats", "ambiguous_dates")
            for c in targets:
                ambiguous = bool(by_col.get((c, "ambiguous_dates")))
                ops.append(_op(c, "Date format", "standardize_date", f"You asked for dates in {fmt} format.", 0.9,
                               ids=issue_ids(c, "mixed_date_formats", "ambiguous_dates"), date_format=fmt, date_order=order,
                               human=ambiguous and order is None,
                               question="Are dates like 05/04/2023 day-first or month-first?" if ambiguous and order is None else None))
                if ambiguous and order is None:
                    clarifications.append(f"'{c}' has ambiguous dates: choose day-first or month-first before converting.")
        if re.search(r"\b(missing|blank|empty|null|gaps?)\b", low):
            strategy = ("mark_as_unknown" if "unknown" in low else "leave_blank" if re.search(r"leave .*blank", low)
                        else "flag_for_review")
            targets = cols or cols_with("missing_values")
            for c in targets:
                ops.append(_op(c, "Missing values", "suggest_missing_value_action",
                               f"You asked to handle missing values ({strategy.replace('_', ' ')}).", 0.9,
                               ids=issue_ids(c, "missing_values"), missing_strategy=strategy))
        if re.search(r"\b(standardi[sz]e|normali[sz]e|unify|consolidate|fix|clean)\b", low) and not re.search(r"\bdates?\b", low) \
                and not re.search(r"\b(space|whitespace|case)\b", low) and cols:
            for c in cols:
                cat = by_col.get((c, "category_variants"), []) + by_col.get((c, "inconsistent_booleans"), [])
                mapping = {k: v for i in cat for k, v in i.details.get("mapping", {}).items()}
                if mapping:
                    ops.append(_op(c, "Inconsistent categories", "standardize_categories",
                                   "You asked to standardise these values; variants are mapped to the most common spelling.",
                                   0.85, ids=[i.id for i in cat],
                                   mapping=[MappingPair(from_value=k, to_value=v) for k, v in mapping.items()]))
                elif by_col.get((c, "inconsistent_capitalisation")):
                    ops.append(_op(c, "Inconsistent capitalisation", "standardize_case", "You asked to standardise this column.",
                                   0.8, ids=issue_ids(c, "inconsistent_capitalisation"), case_style="title"))
                if by_col.get((c, "leading_trailing_spaces")) or by_col.get((c, "repeated_spaces")):
                    ops.append(_op(c, "Extra spaces", "trim_whitespace", "Removing stray spaces is part of standardising.",
                                   0.95, ids=issue_ids(c, "leading_trailing_spaces", "repeated_spaces")))
                elif not mapping and not by_col.get((c, "inconsistent_capitalisation")):
                    nothing_to_do.append(c)
        if re.search(r"\b(trim|whitespace|extra spaces?|spaces)\b", low):
            for c in cols or cols_with("leading_trailing_spaces", "repeated_spaces"):
                ops.append(_op(c, "Extra spaces", "trim_whitespace", "You asked to remove extra spaces.", 0.98,
                               ids=issue_ids(c, "leading_trailing_spaces", "repeated_spaces")))
        case = re.search(r"\b(upper|lower|title|proper|sentence)\s*-?\s*case|\bcapitali[sz]", low)
        if case:
            style = {"upper": "upper", "lower": "lower", "sentence": "sentence"}.get(case.group(1) or "", "title")
            for c in cols:
                ops.append(_op(c, "Capitalisation", "standardize_case", f"You asked for {style} case.", 0.9, case_style=style))
        if re.search(r"\b(numeric|numbers?|currency|rupee|₹|\$)", low) and re.search(r"\b(convert|remove|strip|make|change|fix)", low):
            for c in cols or cols_with("formatted_numbers", "numbers_stored_as_text"):
                ops.append(_op(c, "Numbers stored as text", "convert_to_numeric", "You asked to convert values to numbers.",
                               0.9, ids=issue_ids(c, "formatted_numbers", "numbers_stored_as_text")))
        if re.search(r"\b(outliers?|unusual|extreme)", low):
            for c in cols or cols_with("outliers"):
                ops.append(_op(c, "Extreme values", "flag_outliers", "You asked to flag outliers.", 0.85, ids=issue_ids(c, "outliers")))
        if re.search(r"\bemails?\b", low) and re.search(r"\b(valid|check|flag|verify|invalid)", low):
            for c in cols or [c for c in columns if "mail" in c.lower()]:
                ops.append(_op(c, "Invalid emails", "validate_column_values", "You asked to check email addresses.", 0.9,
                               ids=issue_ids(c, "invalid_emails"), validation_rule="email"))
        if re.search(r"\bnegative", low) and re.search(r"\b(flag|check|find|identify|validate)", low):
            for c in cols or cols_with("unexpected_negatives"):
                ops.append(_op(c, "Negative values", "validate_column_values", "You asked to check for negative values.",
                               0.9, ids=issue_ids(c, "unexpected_negatives"), validation_rule="non_negative"))

        if len(ops) > before:
            understood.append(clause)
        elif cols and set(cols) <= set(nothing_to_do):
            understood.append(clause)
            clarifications.append(f"“{clause}”: no inconsistent values were found in {', '.join(cols)}, so there is "
                                  "nothing to standardise.")
        else:
            unsupported.append(f"“{clause}”: not recognised as a supported cleaning step"
                               + (" (no matching column found)." if not cols else "."))

    if forbid:
        ops = [o for o in ops if o.action != "remove_exact_duplicates"]
    return NLPlan(understood_request="; ".join(understood) or "No supported steps recognised.",
                  operations=ops, forbid_row_deletion=forbid, unsupported_requests=unsupported,
                  clarifications=clarifications)


def plan_to_analysis(plan: NLPlan) -> AIAnalysis:
    """Wrap a plan so the standard validator can check it against the data."""
    return AIAnalysis(dataset_description=plan.understood_request, columns=[], recommendations=plan.operations,
                      warnings=plan.unsupported_requests)
