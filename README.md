<div align="center">

# AI Excel Data Cleaning Assistant

**Turn messy spreadsheets into clean, documented data, and approve every change yourself.**

[![Tests](https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant/actions/workflows/tests.yml)
![Version 1.0.0](https://img.shields.io/badge/version-1.0.0-4F46E5)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![Streamlit 1.68](https://img.shields.io/badge/streamlit-1.68-FF4B4B?logo=streamlit&logoColor=white)
![Pandas 3.1](https://img.shields.io/badge/pandas-3.1-150458?logo=pandas&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-008a17)](LICENSE)

[Results](#results) · [Features](#features) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Documentation](#documentation)

<img src="docs/images/reports.png" alt="Reports and Export page showing the quality score rising from 92.5 to 96.8" width="860">

</div>

## Overview

Upload an Excel or CSV file and the app finds what is wrong with it: duplicates,
mixed date formats, misspelt categories, numbers stored as text, invalid emails
and more. It proposes a fix for each problem, you approve, edit or reject it, and
you download a cleaned workbook with a log of every changed cell.

The AI only gives advice. It picks from a fixed list of cleaning operations, and
tested Python code makes the changes. Without an API key, the app runs offline
with a built-in rule engine.

## Results

These charts come from a real run on the included
[employee sample](data/sample_files/employees_messy.xlsx) (130 rows, 8 columns),
using the offline rule engine with every recommendation approved.

| Issues found | Fully resolved | Partly resolved | Flagged for a person | Changes logged |
|:---:|:---:|:---:|:---:|:---:|
| **26** | **14** | **2** | **10** | **308** |

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/quality-score-dark.svg">
  <img src="docs/images/quality-score-light.svg" alt="Quality score before and after cleaning. Overall 92.5 to 96.8, completeness 96.9 unchanged, uniqueness 93.6 to 96.7, validity 90.0 to 95.9, consistency 85.0 to 99.7, accuracy 94.5 to 94.2." width="860">
</picture>
</p>

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/problems-dark.svg">
  <img src="docs/images/problems-light.svg" alt="Cells affected by the most common formatting problems, before and after cleaning. Most fall to zero; 23 invalid emails are flagged for review." width="860">
</picture>
</p>

The 308 logged changes are 302 edited cells and 6 removed duplicate rows.

Completeness does not rise because the app never invents missing values, and
accuracy stays level because implausible salaries are flagged, not altered.
The score is an indicator of tidiness, not proof that the data is factually correct.

To redraw the charts, run `python scripts/generate_readme_charts.py`.

## Features

| | Feature | What you get |
|:---:|---|---|
| 📥 | **Upload and preview** | `.xlsx`, `.xlsm`, `.xls` and `.csv`, with worksheet choice and automatic encoding, delimiter and column type detection |
| 🔍 | **Issue detection** | Missing values, exact and fuzzy duplicates, inconsistent categories, mixed or impossible dates, currency text, invalid emails and outliers, each with a severity and an explanation |
| 🤖 | **AI recommendations** | Suggestions based on a compact, redacted profile, checked against your data before you see them |
| 💬 | **Plain-English cleaning** | Type *"standardise department names, flag missing salaries, do not delete any records"* and get a plan to approve |
| ✅ | **Validated cleaning** | Steps run in a safe order, each result is checked independently, and you can undo at any time |
| 📊 | **Quality dashboard** | A transparent 0 to 100 score over five dimensions, before and after |
| 📤 | **Exports** | A 6-sheet Excel workbook, CSV and an HTML report |
| 🔁 | **Templates and batch** | Save a plan, reuse it on next month's file or on 20 files at once, and review past runs |

### Screenshots

| Find the problems | Review each fix |
|:---:|:---:|
| <img src="docs/images/data-quality.png" alt="Data Quality page with 26 detected issues grouped by category"> | <img src="docs/images/recommendations.png" alt="Recommendation cards with approve and reject buttons"> |
| **Apply and validate** | **Start from a file or a sample** |
| <img src="docs/images/workspace.png" alt="Cleaning Workspace showing the validated result"> | <img src="docs/images/home.png" alt="Home page with file upload and sample datasets"> |

## How it works

```mermaid
flowchart LR
    A["Upload<br/>Excel or CSV"] --> B["Profile and<br/>detect issues"]
    B --> C["AI or rule-based<br/>recommendations"]
    B --> D["Plain-English<br/>request"]
    C --> E{"You approve,<br/>edit or reject"}
    D --> E
    E -->|approved| F["Apply steps<br/>in Python"]
    F --> G["Validate<br/>and score"]
    G --> H["Export workbook,<br/>CSV and report"]
    G -.->|undo or adjust| E

    classDef decision fill:#4F46E5,stroke:#4F46E5,color:#ffffff
    class E decision
```

### Architecture

The data logic is plain Python with no Streamlit code in it, so it can be tested
on its own.

```mermaid
flowchart TB
    subgraph UI["Streamlit interface"]
        direction LR
        P["<b>app_pages/</b><br/>8 pages"] --- U["<b>utils/</b><br/>session, charts, loaders"]
    end
    subgraph CORE["Core logic in modules/"]
        direction LR
        A["<b>Read</b><br/>file_handler<br/>type_inference"] --> B["<b>Analyse</b><br/>data_profiler<br/>issue_detector"]
        B --> C["<b>Recommend</b><br/>ai_engine, nl_planner<br/>recommendation_validator"]
        C --> D["<b>Clean</b><br/>cleaning_engine<br/>validation_engine"]
        D --> E["<b>Report</b><br/>quality_score<br/>report_generator"]
    end
    UI <--> CORE
    CORE <-.->|"redacted profile only"| LLM(["OpenAI API (optional)"])
    CORE --> DB[("SQLite run history")]
```

### Safety rules

- **Your upload is never modified.** Cleaned data is kept separately.
- **AI output is never run as code.** It must match a strict schema of predefined operations.
- **Nothing is invented.** Missing values are flagged, left blank or marked "Unknown", never filled with zeros or averages.
- **Ambiguous dates are never guessed.** For `05/04/2023`, you choose day-first or month-first.
- **Only exact duplicates can be deleted**, and only with your approval. Possible duplicates are flagged.
- **Personal data is redacted** before anything goes to the AI. This is on by default.
- **Exports cannot carry live formulas** from an uploaded file.

### Quality score

| Dimension | Weight | Share of cells or rows that |
|---|:---:|---|
| Completeness | 30% | are not missing |
| Validity | 25% | have no format problems |
| Uniqueness | 20% | are not duplicate rows or repeated key values |
| Consistency | 15% | are spaced, capitalised and named the same way |
| Accuracy | 10% | are plausible numbers, with no unexpected negatives or extreme outliers |

You can change the weights in [`config/settings.py`](config/settings.py). Flagged
values still count against the score, because flagging does not fix them.

## Quick start

You need Python 3.12 or newer. The project is developed and tested on 3.13.

```bash
git clone https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant.git
cd AI-excel-data-cleaning-assistant

python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1

pip install -r requirements.txt
streamlit run app.py               # opens http://localhost:8501
```

Choose a sample on the Home page, click **Load sample**, and follow the
[user guide](docs/USER_GUIDE.md).

### Turn on the AI (optional)

Copy `.env.example` to `.env` and add your key. The AI adds column understanding
and synonyms that rules cannot know, such as `HR` = `Human Resources`.

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | empty | Your OpenAI key. Leave it empty to stay offline. |
| `OPENAI_MODEL` | `gpt-6-luna` | The model to use |
| `LLM_PROVIDER` | `openai` | Set to `offline` to never contact an AI service |
| `AI_REDACT_PERSONAL_DATA` | `true` | Hides names, emails and phone numbers from the AI |
| `MAX_FILE_SIZE_MB` | `50` | Upload limit |

## Testing

```bash
python -m pytest
```

The 226 tests take about 10 seconds and need no API key. They cover every
cleaning action, the safety rules, scoring, exports, AI redaction and full runs
through the app's pages. GitHub Actions runs them on every pull request and on
every push to `main`.

## Tech stack

| Area | Tools |
|---|---|
| Interface | Streamlit, Plotly |
| Data | Pandas, NumPy, OpenPyXL, RapidFuzz |
| AI | OpenAI structured outputs, Pydantic |
| Storage | SQLite |
| Quality | Pytest, GitHub Actions |
| Deployment | Streamlit Community Cloud, Docker |

## Project structure

```text
├── app.py            Entry point and navigation
├── app_pages/        One file per page
├── modules/          Detection, AI, cleaning, validation, scoring and export
├── utils/            Session state, charts and shared interface code
├── config/           Limits, thresholds and score weights
├── data/             Synthetic sample files
├── scripts/          Sample data and README chart generators
├── tests/            226 unit and end-to-end tests
└── docs/             Guides and images
```

## Documentation

| Guide | Contents |
|---|---|
| [User guide](docs/USER_GUIDE.md) | A walkthrough of every feature |
| [Architecture](docs/ARCHITECTURE.md) | Design decisions and a reference for every module |
| [Deployment](docs/DEPLOYMENT.md) | Streamlit Community Cloud, Docker and plain servers |
| [Known limitations](docs/LIMITATIONS.md) | What the app does not do |
| [Changelog](CHANGELOG.md) | Release history |

Before you use real data, note that the app has no user accounts, so deploy it
privately. Exports are new workbooks: original formatting, charts and live
formulas are not carried over. The live OpenAI connection has so far been tested
only with a simulated client.

## License

[MIT](LICENSE). The sample data is synthetic, and all names and emails in it are fictitious.
