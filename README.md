# AI Excel Data Cleaning Assistant

[![Tests](https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant/actions/workflows/tests.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Upload a messy Excel or CSV file, see exactly what is wrong with it, get
AI-assisted cleaning recommendations you approve one by one, and download a
cleaned workbook with a full audit trail.

Built with Python, Pandas, Streamlit, OpenAI structured outputs (optional),
Pydantic, RapidFuzz, Plotly, OpenPyXL and SQLite. **Version 1.0.0.**

## Features

* **Upload and preview** `.xlsx`, `.xlsm`, `.xls` and `.csv` files (encoding and
  delimiter detected), choose a worksheet, see inferred column types.
* **Profiling and issue detection**: missing values, exact and possible
  duplicates (including fuzzy matches), inconsistent categories
  (`FINANCE` / `Finance` / `Fin.`), mixed and impossible dates, numbers stored
  as text (`₹50,000`, `Rs. 45000`), extra spaces, invalid emails, outliers.
  Each issue has a severity, a plain-English explanation and the affected rows.
* **AI recommendations**: the model sees a compact, redacted profile (not the
  whole file) and can only choose from 10 predefined cleaning operations. Every
  suggestion is validated against the data, then you approve, edit or reject it.
  Works offline with a rule engine when no API key is set.
* **Plain-English cleaning**: type *"standardise department names, convert
  joining dates to DD-MM-YYYY, flag missing salaries, do not delete any
  records"* and get a plan of predefined operations to approve.
* **Cleaning with validation**: approved steps run in a safe order from the
  original data; each step is independently verified; every changed cell is
  logged; undo at any time.
* **Quality dashboard**: a transparent 0-100 score over five dimensions, before
  and after.
* **Exports**: a 6-sheet Excel workbook (cleaned data with highlights, original
  data, cleaning log, change details, quality report, remaining issues), CSV,
  and an HTML report.
* **Templates, batch and history**: save an approved plan as a template, apply
  it to next month's file or to 20 files at once, and see past runs.

## Safety rules the app enforces

* The original upload is never modified; cleaned data is kept separately.
* AI output is never executed as code. It must match a strict schema of
  predefined operations, and Python validates every suggestion.
* Missing values are never filled with invented values (no zeros, means or
  guesses). They can be flagged, left blank, or marked "Unknown".
* Ambiguous dates (`05/04/2023`) are never guessed; you choose day-first or
  month-first.
* Only exact duplicates in the original upload can be deleted, and only with
  your approval. Possible duplicates are flagged.
* Personal columns are redacted to shapes before anything is sent to the AI,
  and uploaded values are never written to logs or history.
* Exports cannot carry live formulas (CSV formula-injection protection).

## How it works

```
Upload → Read raw values → Profile → Detect issues ─┬─> AI / rule recommendations ─┐
                                                    └─> Plain-English plan ────────┤
                                                                                   ▼
          Download ← Quality score & report ← Validate ← Apply approved steps ← You approve
```

`modules/` holds all data logic as plain Python (no Streamlit), so it is fully
unit-tested; `app_pages/` and `utils/` are the Streamlit layer. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design.

## Quick start

You need Python 3.11 or newer (developed and tested on 3.13).

```bash
git clone https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant.git
cd AI-excel-data-cleaning-assistant

python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1

pip install -r requirements.txt

cp .env.example .env               # Windows: copy .env.example .env
# optional: put your OpenAI key in .env as OPENAI_API_KEY=sk-...

python -m pytest                   # 226 tests, about 10 seconds, no API key needed
streamlit run app.py               # opens http://localhost:8501
```

Then load a sample from the Home page and follow the
[user guide](docs/USER_GUIDE.md). Without an API key everything works using the
offline rule engine; with a key you also get AI column understanding and
synonym detection (`HR` = `Human Resources`).

## Deployment

[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) covers Streamlit Community Cloud (free
public demo), Docker, and a plain server, plus every configuration variable.
In short, for Community Cloud: push to GitHub, create an app pointing at
`app.py`, pick Python 3.13, and paste your key into **Secrets** (or leave it
out for an offline demo).

## Testing

```bash
python -m pytest                         # everything
python -m pytest tests/test_cleaning_engine.py -q   # one module
```

The suite covers every cleaning action, the never-guess rules, audit logs,
validation, quality scoring, workbook structure and safety, AI redaction (with a
fake OpenAI client, so no test calls the real API), the plain-English planner,
templates, history, batch processing, and end-to-end runs of every page with
Streamlit's `AppTest`. GitHub Actions runs it on every push.

To regenerate the synthetic samples: `python scripts/generate_sample_data.py`
(fixed seed, so the output is identical every time).

## How the quality score works

Each dimension is the percentage of cells (or rows) passing its checks:
Completeness (not missing), Uniqueness (no duplicate rows or key values),
Validity (no format problems), Consistency (no spacing/case/category/format
variations) and Accuracy (numeric plausibility: no unexpected negatives or
extreme outliers; blank where no rule applies). The overall score is a
weighted average using `QUALITY_WEIGHTS` in `config/settings.py`
(30/20/25/15/10 by default). Flagged values still count against the score,
because flagging does not fix them. **The score is an indicator, not proof that
the data is factually correct.**

## Project structure

| File | Purpose |
|---|---|
| `app.py` | Entry point. Page config, sidebar with current dataset, grouped navigation. |
| `config/settings.py` | All limits: max upload size, preview rows, missing-value tokens, thresholds. |
| `modules/file_handler.py` | Validates uploads, detects CSV encoding/delimiter, lists sheets, reads one table with **raw values preserved**. Every failure becomes a `FileHandlingError` with a readable message. |
| `modules/type_inference.py` | Classifies each value (number, formatted number, date, boolean, text) and labels each column by its dominant kind, or *Mixed*. Never changes data. |
| `modules/value_parsing.py` | `to_number()`: converts `₹50,000`, `Rs. 45000`, `12,00,000`, `(300)` to numbers, and returns `None` instead of guessing for `TBD` or `2.5 lakh`. |
| `modules/data_profiler.py` | `profile_dataset()` returns a `DatasetProfile`: totals, missing cells, exact duplicate rows, empty columns, and a `ColumnProfile` per column (counts, uniqueness, top values, numeric stats, whitespace and case-variant hints). |
| `modules/date_analysis.py` | Works out each date's pattern, uses evidence (a day above 12) to settle day/month order per pattern, and labels values valid, ambiguous, invalid or out of range. |
| `modules/category_matching.py` | Groups equivalent categories by case/spacing, punctuation/accents, RapidFuzz spelling similarity and prefixes, and proposes a canonical value with a per-variant confidence. |
| `modules/issue_detector.py` | Rules A to G. `detect_issues()` returns `Issue` objects (severity, explanation, affected rows, examples, suggested predefined action, needs-review flag). |
| `modules/schemas.py` | Pydantic models: `AIAnalysis` (the only shape the AI may return) and `Recommendation` (validated, with the user's decision). |
| `modules/ai_engine.py` | Builds the compact, redacted context; the system prompt; `OpenAIProvider` (Responses API, strict structured output) and `RuleBasedProvider` (offline); batching for wide tables. |
| `modules/recommendation_validator.py` | Checks and repairs AI suggestions against the data, enforces approval policy, computes affected rows and previews. |
| `modules/cleaning_engine.py` | One function per action, `preview_step()` for before/after, and `apply_plan()`, which runs approved steps in a safe order from the original data and produces the transformation log and cell-level change log. |
| `modules/validation_engine.py` | Independently verifies each applied step, row and column counts, new blanks and data types, then re-runs detection to classify each original issue as resolved, partly resolved, flagged or remaining (with a reason). |
| `modules/quality_score.py` | Transparent, configurable 0-100 score across five dimensions, per column and overall, plus a before/after comparison table. |
| `modules/report_generator.py` | Builds the 6-sheet formatted workbook, CSV exports (with formula-injection protection) and the HTML cleaning report. |
| `modules/nl_planner.py` | Turns a plain-English request into an `NLPlan` of predefined operations: `plan_with_ai()` (structured output) or `plan_offline()` (keyword rules). Refuses requests that would invent data and honours "do not delete". |
| `modules/templates.py` | `CleaningTemplate` (Pydantic): build from approved recommendations, save/load as JSON, turn back into a plan for a new file. |
| `modules/history.py` | SQLite store for run history (metadata only) and saved templates. |
| `modules/pipeline.py` | Applies a template to one table or a batch of files, builds the summary table and the zip of cleaned workbooks. |
| `utils/session_manager.py` | The only code that touches `st.session_state`. Keeps `original_df` (never modified) plus recommendations, cleaning results and exports for the current file. |
| `utils/loaders.py` | `st.cache_data` wrappers so files are not re-read on every click, plus `load_into_session()`, the single entry point for loading. |
| `utils/ui.py` | Shared CSS, page headers, metric cards, empty states. |
| `utils/charts.py` | Plotly charts in one consistent style: missing by column, distinct values by column, top values. |
| `utils/rec_cards.py`, `utils/actions.py` | Shared recommendation review cards and the single "apply plan, validate, record history" action used by several pages. |
| `app_pages/ai_recommendations.py` | Generate, inspect what was sent, review and decide on each recommendation. |
| `app_pages/cleaning_workspace.py` | Execution plan with previews, apply/undo, validation summary, before/after comparison and logs. |
| `app_pages/reports_export.py` | Quality dashboard (metrics and charts) and the four downloads. |
| `app_pages/dashboard.py` | Home page: upload, samples, how it works, feature overview. |
| `app_pages/data_preview.py` | File info, worksheet picker, preview with row/column controls, inferred types table. |
| `app_pages/data_quality.py` | Detected issues with filters, details, mappings and affected rows; key-column settings; profile overview charts. |
| `app_pages/nl_cleaning.py` | Plain-English Cleaning page. |
| `app_pages/templates_batch.py` | Save / apply templates and batch processing. |
| `scripts/generate_sample_data.py` | Builds synthetic messy employee and sales datasets with a fixed seed. |
| `tests/` | 226 tests (unit tests plus end-to-end app tests with Streamlit's `AppTest`), including the plain-English planner (including refusals), templates, SQLite history, batch processing, every cleaning action, the never-guess rules, audit logs, validation checks, quality scoring, workbook structure and safety, AI redaction and a fake OpenAI client. No test calls the real API. |
| `docs/` | `ARCHITECTURE.md` (design and decisions), `USER_GUIDE.md` (feature walkthrough), `DEPLOYMENT.md`. |
| `Dockerfile`, `.github/workflows/tests.yml` | Container image and the CI test workflow. |

## Sample data

`data/sample_files/` contains synthetic data only (all names and emails are
fictitious, emails use `example.com`):

* `employees_messy.xlsx` (sheets: Employees, Departments, Notes) and
  `employees_messy.csv`: missing IDs, exact and near duplicates, department
  variants (`FINANCE`, `Fin.`, `HR`), six date formats plus impossible dates,
  salaries with `₹`, `Rs.`, commas, "lakh", negatives, outliers and "TBD",
  extra spaces, broken emails, misspelt locations (`Banglore`, `Hyderbad`),
  missing statuses.
* `sales_messy.csv`: region variants, mixed date formats, quantities as words,
  `$` prices, Yes/Y/TRUE/false booleans, duplicate orders.

## Known limitations

* Reading uses Pandas, so Excel **formulas are read as their last saved
  values** and cell formatting is not carried into the app. The exported
  workbook is a new, cleanly formatted file rather than an
  edited copy of the original.
* Password-protected workbooks are not supported.
* `.xls` files are read with `xlrd`; for best results save as `.xlsx`.
* The first row of each sheet is treated as the header.
* Profiling compares values exactly as stored (as text), so `45000` and
  `45000.0` count as different values. Missing values include blanks and
  placeholder text such as `N/A`, `null`, `-` (full list in `config/settings.py`).
* Numbers with a decimal comma (`3,50 €`) are not converted, because `3,50`
  could mean 3.5 or a typo for 350; they are reported for you to decide.
* Numeric statistics skip values that do not convert unambiguously, and the
  profile shows how many were skipped.
* Rule-based detection cannot know synonyms such as `HR` = `Human Resources`
  or `Bombay` = `Mumbai`; that is the AI's job. Abbreviations caught
  by prefix (`Fin` → `Finance`) get low confidence and always need review.
* Fuzzy duplicate matching compares the text columns of every pair of rows
  (numbers and Yes/No values must match exactly), so it is skipped above
  5,000 rows (normalised matching still runs). Thresholds are in `config/settings.py`.
* Outliers use Tukey's fences with k = 3 (far-out values only), and columns
  with 10 or fewer distinct numbers (price lists, ratings) are skipped.
* The live OpenAI call is covered by tests with a fake client only. If your
  account cannot use `gpt-6-luna`, the app says so; set `OPENAI_MODEL` in `.env`.
* With `store=False`, OpenAI does not keep the request for later retrieval,
  but the request still leaves your machine. Keep redaction on for real
  personal data, and check your organisation's policy before using real data.
* In the app, standardised dates are text in the format you chose; in the
  exported workbook they are real Excel dates with that display format.
* **Workbook preservation:** the export is a new workbook. Formulas in the
  upload are exported as their last saved values, and original formatting,
  colours, merged cells, comments, charts and other sheets are not carried
  over. Only the selected worksheet is cleaned.
* Text beginning with `=` is always written as text, so nothing from an upload
  can become a live formula. In CSV exports, values starting with `=`, `+`,
  `@` or `-` followed by a non-digit are prefixed with `'` for the same reason.
* There are no user accounts. Deploy it privately (or behind a login) for
  anything other than the synthetic demo data.
* Not yet verified against the live OpenAI API or in every browser; the AI
  path is tested with a fake client.

## Licence

MIT, see [LICENSE](LICENSE). The sample data is synthetic; names and emails are fictitious.
