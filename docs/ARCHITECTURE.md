# Architecture guide

This document answers the "first task": the overall architecture, the user
workflow, how Python, Pandas, Streamlit and Generative AI work together, the
packages to use, the folder structure, and the development phases.

---

## 1. The big idea in one paragraph

The app is a pipeline of small, single-purpose Python modules wrapped in a
Streamlit user interface. **Python does every change to the data**, using a
fixed menu of tested cleaning functions. **The AI never touches the data.** It
reads a compact summary (column names, statistics, a few sample values and the
problems Python found) and replies with a structured JSON *plan* that picks
items from that same fixed menu. The plan is validated with Pydantic, shown to
the user, and only the parts the user approves are executed by Python. The
original data is kept untouched the whole time, and every applied change is
logged.

```
                ┌───────────────────────── Streamlit UI (app_pages/) ─────────────────────────┐
                │ Home  →  Data Preview  →  Data Quality  →  AI Recs  →  Workspace  →  Export │
                └───────┬─────────────────────┬──────────────────────┬─────────────────┬──────┘
                        │ session_manager (st.session_state: original_df, working_df, plan, log)
   ┌────────────────────▼───┐   ┌─────────────▼─────────┐   ┌────────▼─────────┐   ┌───▼──────────────┐
   │ file_handler           │   │ data_profiler         │   │ ai_engine        │   │ cleaning_engine  │
   │ bytes → DataFrame      │──▶│ issue_detector        │──▶│ (LLM, JSON only) │──▶│ approved ops only│
   │ type_inference         │   │ facts about the data  │   │ recommendation_  │   │ + cleaning log   │
   └────────────────────────┘   └───────────────────────┘   │ validator        │   └───┬──────────────┘
                                                            └──────────────────┘       │
                                   ┌───────────────────┐   ┌──────────────────┐   ┌────▼─────────────┐
                                   │ report_generator  │◀──│ quality_score    │◀──│ validation_engine│
                                   │ Excel / CSV       │   │ before vs after  │   │ checks results   │
                                   └───────────────────┘   └──────────────────┘   └──────────────────┘
```

## 2. Layers and how modules communicate

| Layer | Folder | Knows about Streamlit? | Job |
|---|---|---|---|
| UI | `app.py`, `app_pages/` | Yes | Layout, widgets, messages. No business logic. |
| Glue | `utils/` | Yes (`session_manager`, `loaders`, `ui`) | Session state, caching, shared styling. |
| Core | `modules/` | **No** | Pure Python + Pandas. Takes DataFrames/bytes, returns DataFrames/dataclasses. |
| Config | `config/settings.py` | No | Every limit and threshold in one place. |

Rules that keep this clean:

1. **Modules talk through plain data, not through each other's internals.**
   `file_handler` returns a `LoadedDataset`; `data_profiler` takes a DataFrame
   and returns a profile; `issue_detector` returns a list of `Issue` objects;
   `ai_engine` takes the profile + issues and returns validated
   `Recommendation` objects; `cleaning_engine` takes the DataFrame + approved
   recommendations and returns a new DataFrame + log entries.
2. **Core modules never import Streamlit.** That makes them unit-testable and
   reusable from a script, an API or a scheduled job.
3. **Pages never read `st.session_state` keys directly.** They go through
   `utils/session_manager.py`, which is the only place that knows key names
   and the only place that can replace the original DataFrame.
4. **The original DataFrame is read-only.** `get_original_df()` hands out
   copies. Cleaning always works on `working_df` or on fresh copies.

## 3. The complete user workflow

1. **Upload** an Excel/CSV file (Home). `file_handler` validates type, size,
   emptiness and corruption, detects CSV encoding and delimiter, and lists
   worksheets.
2. **Choose a worksheet** and **preview** it (Data Preview). Only up to 1,000
   rows ever go to the browser. `type_inference` labels each column (Number,
   Number formatted as text, Date, Boolean, Text, Mixed, Empty).
3. **Profile** (Phase 2): per-column counts, missing %, uniques, min/max/mean/
   median, top values.
4. **Detect issues** (Phase 3): deterministic rules for blanks, duplicates,
   whitespace/case problems, invalid or ambiguous dates, numbers stored as
   text, currency symbols, outliers, Boolean variants, category variants
   (RapidFuzz).
5. **AI understanding + recommendations** (Phase 4): the AI receives the
   compact profile and issue list, explains what each column means, and
   returns recommendations restricted to the predefined action types. Pydantic
   rejects anything that does not match the schema; a second check rejects
   mappings that reference values not in the data, or unsupported actions.
6. **Review** (Phase 5): approve, reject or edit each recommendation; preview
   the effect on affected rows.
7. **Execute**: `cleaning_engine` runs approved operations only, in order, and
   writes a log entry for each (column, action, rows affected, before/after
   examples, who approved).
8. **Validate**: `validation_engine` confirms the operations did what they
   claimed, that no unintended blanks appeared, that row counts only changed
   where a deletion was approved, and lists what remains.
9. **Score** (Phase 6): completeness, uniqueness, validity, consistency (and
   accuracy only where a rule exists), before vs after, with weights in
   `settings.py`.
10. **Export**: workbook with Cleaned_Data, Original_Data, Cleaning_Log,
    Data_Quality_Report, Remaining_Issues; plus CSV and a report.

## 4. How Python, Pandas, Streamlit and Generative AI interact

* **Streamlit** reruns `app.py` top to bottom on every click. Anything that
  must survive a rerun lives in `st.session_state`. Expensive work (reading a
  workbook, inferring types) is wrapped in `st.cache_data` so reruns are fast.
* **Pandas** holds the table. We read CSVs with `dtype=str` and
  `keep_default_na=False` and Excel with `dtype=object`, so the DataFrame holds
  the *raw* values. Pandas will not silently turn `"N/A"` into NaN or
  `"00123"` into `123`. Every later change is an explicit, logged step.
* **Python (our modules)** owns all logic: detection rules, transformations,
  validation and scoring. It is deterministic: the same input gives the same
  output, which is what makes the audit log meaningful.
* **Generative AI** is an advisor. It only sees a compact JSON summary (never
  the full file), and it can only answer in a fixed JSON schema. It is good at
  what rules are bad at: guessing that `Joining Dt` is a hire date, that
  `Fin.` and `FINANCE` are the same department, or that a negative salary is
  suspicious. Its output is data we validate, never code we run.

Why this split matters: it keeps results reproducible and explainable, it
stops the model from inventing values, it keeps most of the user's data out of
the API call (privacy and cost), and it means the app still works (rules only)
when no API key is configured.

## 5. Packages and versions

Pinned to the latest stable releases on PyPI as of December 2026, tested on
Python 3.13 (3.11+ should work).

| Package | Version | Phase | Why |
|---|---|---|---|
| streamlit | 1.68.0 | 1 | UI, multipage navigation, caching |
| pandas | 3.1.2 | 1 | DataFrames, CSV/Excel I/O |
| numpy | 2.5.5 | 1 | Numeric operations |
| openpyxl | 3.1.5 | 1 | Read/write .xlsx, formatting in exports |
| xlrd | 2.0.2 | 1 | Read legacy .xls (read only) |
| python-dotenv | 1.2.4 | 1 | Settings and API keys from `.env` |
| pytest | 9.2.0 | 1 | Unit tests |
| plotly | 7.2.0 | 2 | Interactive charts |
| rapidfuzz | 4.0.1 | 3 | Fuzzy category and duplicate matching |
| pydantic | 2.14.4 | 4 | Validate AI JSON against a schema |
| openai | 3.74.1 | 4 | LLM client (behind a provider interface); default model `gpt-6-luna` |

Deliberately **not** added yet: Pandera (custom Pandas rules in
`validation_engine` cover our needs with less to learn; we can add it later),
SQLAlchemy (history in Phase 7 uses Python's built-in `sqlite3`, which is enough for two small tables), LangChain (a thin
provider interface is simpler and easier to test).

## 6. Folder structure

```
excel-cleaning-assistant/
├── app.py                    # entry point: page config, sidebar, navigation
├── requirements.txt
├── pytest.ini
├── .env.example  .gitignore
├── .streamlit/config.toml    # theme, upload limit
├── config/settings.py        # every limit and threshold
├── modules/                  # core logic, no Streamlit
│   ├── file_handler.py       # Phase 1 ✓
│   ├── type_inference.py     # Phase 1 ✓ (new: shared by profiler + detector)
│   ├── value_parsing.py      # Phase 2 ✓ (text → number, no guessing)
│   ├── data_profiler.py      # Phase 2 ✓
│   ├── date_analysis.py      # Phase 3 ✓ (date patterns, day/month evidence)
│   ├── category_matching.py  # Phase 3 ✓ (equivalent categories, RapidFuzz)
│   ├── issue_detector.py     # Phase 3 ✓
│   ├── ai_engine.py          # Phase 4 ✓ (context, prompt, OpenAI + offline providers)
│   ├── schemas.py            # Phase 4 ✓ (Pydantic models for AI output + recommendations)
│   ├── recommendation_validator.py  # Phase 4 ✓
│   ├── cleaning_engine.py    # Phase 5 ✓
│   ├── validation_engine.py  # Phase 5 ✓
│   ├── quality_score.py      # Phase 6 ✓
│   ├── report_generator.py   # Phase 6 ✓
│   ├── nl_planner.py         # Phase 7 ✓ (plain-English request → predefined operations)
│   ├── templates.py          # Phase 7 ✓ (reusable cleaning templates, JSON)
│   ├── history.py            # Phase 7 ✓ (SQLite: run metadata + saved templates)
│   └── pipeline.py           # Phase 7 ✓ (template on one table / batch of files)
├── app_pages/                # one file per page
├── utils/
│   ├── session_manager.py    # the only owner of st.session_state
│   ├── loaders.py            # st.cache_data wrappers around modules
│   ├── ui.py                 # CSS, headers, metric cards
│   ├── charts.py             # Plotly chart builders
│   ├── rec_cards.py          # shared recommendation review cards
│   ├── actions.py            # apply → validate → record history
│   └── helpers.py
├── scripts/generate_sample_data.py
├── data/sample_files/        # synthetic messy datasets
├── docs/                     # ARCHITECTURE, USER_GUIDE, DEPLOYMENT
├── tests/                    # unit tests + AppTest end-to-end tests
├── outputs/
├── Dockerfile  .dockerignore
├── .github/workflows/tests.yml
├── LICENSE  CHANGELOG.md
```

Changes from the suggested structure, and why:

* **`app_pages/` instead of `pages/`.** We use Streamlit's modern
  `st.navigation` API, which gives grouped sidebar sections, icons and clean
  URLs. A folder named `pages/` would trigger Streamlit's older automatic page
  discovery and conflict with it.
* **`modules/type_inference.py`** is split out because the preview, profiler
  and issue detector all need it.
* **`utils/loaders.py` and `utils/ui.py`** keep caching and styling out of
  both the pages and the core modules.
* **`modules/schemas.py`** holds all Pydantic models in one place.

## 7. Development phases

| Phase | Delivers | Done when |
|---|---|---|
| 1 Basic app | Upload, sheet selection, preview, type inference, samples, tests | ✓ Done |
| 2 Profiling | `data_profiler`, `value_parsing`, profile table, Plotly charts | ✓ Done (93 tests) |
| 3 Issue detection | `issue_detector` with rules A–G, `date_analysis`, `category_matching`, Data Quality page | ✓ Done (124 tests) |
| 4 AI | Provider interface, prompt, Pydantic schema, validator, AI page | ✓ Done (149 tests) |
| 5 Cleaning | Transformation functions, approval UI, log, before/after, validation engine | ✓ Done (171 tests) |
| 6 Dashboard + export | Quality score, charts, multi-sheet Excel, CSV, report | ✓ Done (184 tests) |
| 7 Advanced | Natural-language cleaning, fuzzy duplicates, templates, batch, history | ✓ Done (206 tests) |
| 8 Ship | Tests, docs, deploy to Streamlit Community Cloud, GitHub polish | ✓ Done (226 tests, CI, Docker, deployment guide) |
