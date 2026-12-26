# AI Excel Data Cleaning Assistant

[![Python
3.13](https://img.shields.io/badge/Python-3.13-blue.svg)](https://www.python.org/)
[![License:
MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/Tests-226%20passing-brightgreen.svg)](#testing)

An easy-to-use data cleaning application that helps you find and fix
problems in Excel and CSV files. It checks your data, explains the
issues in simple language, and suggests cleaning steps for you to review
and approve. You stay in control of every change.

The application also creates a cleaned workbook, a quality report, and a
detailed audit trail so you can see what changed.

**Version:** 1.0.0

------------------------------------------------------------------------

## Table of Contents

-   [Key Features](#key-features)
-   [How It Works](#how-it-works)
-   [Data Quality Score](#data-quality-score)
-   [Safety and Data Protection](#safety-and-data-protection)
-   [Technology Stack](#technology-stack)
-   [Getting Started](#getting-started)
-   [Testing](#testing)
-   [Deployment](#deployment)
-   [Project Structure](#project-structure)
-   [Sample Data](#sample-data)
-   [Known Limitations](#known-limitations)
-   [Documentation](#documentation)

## Key Features

### 1. Upload and Preview Data

-   Upload Excel files (`.xlsx`, `.xlsm`, `.xls`) and CSV files.
-   Automatically detect CSV encoding and delimiters.
-   Select a worksheet and preview the data.
-   View the application's suggested data type for each column.

### 2. Find Data Quality Problems

The application checks for common data issues, including:

-   Missing values and empty columns.
-   Exact duplicates and possible duplicate records.
-   Similar category names, such as `FINANCE`, `Finance`, and `Fin.`.
-   Mixed, invalid, impossible, or unclear dates.
-   Numbers stored as text, such as `₹50,000` and `Rs. 45000`.
-   Extra spaces and inconsistent text formats.
-   Invalid email addresses.
-   Unusual numeric values and outliers.

Each detected issue includes its severity, a simple explanation,
affected rows, and a suggested action.

### 3. AI-Assisted Cleaning Recommendations

-   AI analyses a short, redacted summary of the dataset rather than the
    complete file.
-   It can recommend only from 10 predefined cleaning operations.
-   Every recommendation is checked against the actual data.
-   Review each suggestion and approve, edit, or reject it.
-   If an OpenAI API key is not available, the application uses its
    offline rule-based engine.

### 4. Clean Data Using Simple Instructions

Describe the changes you want in everyday language. For example:

> Standardise department names, convert joining dates to DD-MM-YYYY,
> flag missing salaries, and do not delete any records.

The application converts your request into a plan of predefined
operations. You can review and approve the plan before anything is
changed.

### 5. Review, Apply, and Undo Changes

-   Preview the expected result before applying a cleaning step.
-   Apply only the steps you approve.
-   Run each approved step from the original uploaded data in a
    controlled order.
-   Validate each step independently.
-   Record every changed cell in the change log.
-   Undo cleaning changes when required.

### 6. Data Quality Dashboard

View an overall data quality score from 0 to 100. Compare the results
before and after cleaning, with a breakdown across five quality
dimensions.

### 7. Export Reports

Download: - A formatted Excel workbook with six sheets. - A cleaned CSV
file. - An HTML cleaning report.

The Excel workbook contains cleaned data with highlights, original data,
cleaning log, cell-level change details, quality report, and remaining
issues.

### 8. Templates, Batch Processing, and History

-   Save an approved cleaning plan as a reusable template.
-   Apply a saved template to another file.
-   Clean multiple files in one batch.
-   Review previous cleaning runs.

## How It Works

The application follows a review-first workflow. It does not make
unapproved changes to your data.

``` mermaid
flowchart TD
    A[Upload Excel or CSV file] --> B[Read original data]
    B --> C[Profile the dataset]
    C --> D[Detect data quality issues]
    D --> E[Generate AI or rule-based recommendations]
    D --> F[Create a plain-English cleaning plan]
    E --> G[Review recommendations]
    F --> G
    G --> H{User approval}
    H -->|Approve| I[Apply predefined cleaning steps]
    H -->|Edit or reject| G
    I --> J[Validate changes]
    J --> K[Calculate quality score]
    K --> L[Generate reports and audit trail]
    L --> M[Download cleaned files]
```

The `modules/` folder contains the main data-processing logic and does
not depend on Streamlit. The `app_pages/` and `utils/` folders contain
the user interface and supporting functions. For more information, see
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Data Quality Score

The application calculates a score from 0 to 100 using five dimensions.
Each dimension measures how well the data meets its checks.

  ------------------------------------------------------------------------
  Dimension             What it checks                              Weight
  --------------------- --------------------- ----------------------------
  Completeness          Whether required                               30%
                        values are present    

  Uniqueness            Whether duplicate                              20%
                        rows or key values    
                        exist                 

  Validity              Whether values follow                          25%
                        expected formats and  
                        rules                 

  Consistency           Whether spacing,                               15%
                        case, categories, and 
                        formats are           
                        consistent            

  Accuracy              Whether numeric                                10%
                        values are plausible, 
                        including unexpected  
                        negatives or extreme  
                        outliers              
  ------------------------------------------------------------------------

### Default Score Weighting

``` mermaid
pie showData
    title Data Quality Score Weights
    "Completeness — 30%" : 30
    "Uniqueness — 20%" : 20
    "Validity — 25%" : 25
    "Consistency — 15%" : 15
    "Accuracy — 10%" : 10
```

The overall score is a weighted average. The default weights are
configured in `config/settings.py` and can be changed.

**Important:** An issue that is only flagged still counts against the
score because flagging does not fix the data. The score is a useful
quality indicator, but it does not prove that the data is factually
correct.

## Safety and Data Protection

The application is designed to keep cleaning decisions transparent and
under the user's control.

-   **Original data is protected:** The uploaded file is never modified.
    Cleaning is performed on a separate copy.
-   **AI suggestions are restricted:** AI output is never run as code.
    It must follow a strict schema containing predefined operations.
-   **No invented values:** Missing values are not automatically
    replaced with zeros, averages, or guesses. They can be flagged, left
    blank, or marked as `Unknown`.
-   **Unclear dates are not guessed:** For dates such as `05/04/2023`,
    the user must choose day-first or month-first interpretation.
-   **Duplicate deletion requires approval:** Only exact duplicates in
    the original upload can be deleted, and only after user approval.
    Possible duplicates are flagged for review.
-   **Personal data is redacted:** Personal columns are converted to
    general patterns before information is sent to AI. Uploaded values
    are not stored in logs or history.
-   **Exports are protected:** Formula-injection safeguards prevent
    uploaded text from becoming active spreadsheet formulas.

## Technology Stack

  Technology                  Purpose
  --------------------------- -----------------------------------------
  Python                      Main programming language
  Pandas                      Reading and processing tabular data
  Streamlit                   Web application interface
  OpenAI structured outputs   Optional AI-assisted recommendations
  Pydantic                    Data schemas and validation
  RapidFuzz                   Similarity matching for category values
  Plotly                      Data quality charts
  OpenPyXL                    Excel workbook creation and formatting
  SQLite                      Run history and saved templates
  Pytest                      Automated testing

## Getting Started

### Requirements

-   Python 3.11 or newer.
-   Python 3.13 is the development and test version.
-   Git.

### 1. Clone the Repository

``` bash
git clone https://github.com/Kajal-ctrl6/AI-excel-data-cleaning-assistant.git
cd AI-excel-data-cleaning-assistant
```

### 2. Create and Activate a Virtual Environment

``` bash
python -m venv .venv
```

**Windows PowerShell:**

``` powershell
.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

``` bash
source .venv/bin/activate
```

### 3. Install Dependencies

``` bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Copy the example environment file:

**Windows:**

``` powershell
copy .env.example .env
```

**macOS / Linux:**

``` bash
cp .env.example .env
```

Open `.env` and add your OpenAI API key if you want to use the AI
features:

``` env
OPENAI_API_KEY=your-api-key
```

The API key is optional. Without it, the application uses the offline
rule-based engine.

### 5. Run the Tests

``` bash
python -m pytest
```

The project includes 226 tests and does not require an API key to run
them.

### 6. Start the Application

``` bash
streamlit run app.py
```

Open the local address shown by Streamlit, normally:

``` text
http://localhost:8501
```

Load a sample file from the Home page to explore the application.

With no API key, the offline rule engine remains available. With an API
key, the application can also provide AI-based column understanding and
synonym detection, such as recognising `HR` and `Human Resources` as
related categories.

## Testing

Run the complete test suite:

``` bash
python -m pytest
```

Run one test module:

``` bash
python -m pytest tests/test_cleaning_engine.py -q
```

The 226 tests cover:

-   Cleaning operations and validation.
-   Rules that prevent the application from guessing missing values or
    ambiguous dates.
-   Audit logs and cell-level change records.
-   Data quality scoring.
-   Excel workbook structure and export safety.
-   AI data redaction, using a simulated OpenAI client.
-   Plain-English cleaning plans and request refusals.
-   Templates, history, and batch processing.
-   End-to-end page tests using Streamlit's `AppTest`.

The automated tests use a fake OpenAI client. They do not make calls to
the real OpenAI API. GitHub Actions runs the test suite on every push.

To regenerate the synthetic sample files, run:

``` bash
python scripts/generate_sample_data.py
```

The script uses a fixed random seed, so it produces the same sample data
each time.

## Deployment

Deployment instructions are available in
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md). The guide covers:

-   Streamlit Community Cloud.
-   Docker.
-   Deployment on a standard server.
-   Application configuration variables.

For a basic Streamlit Community Cloud deployment:

1.  Push the project to GitHub.
2.  Create a new Streamlit app and select `app.py`.
3.  Choose Python 3.13.
4.  Add the OpenAI API key to the app's Secrets if AI features are
    required.

You can also deploy without an API key for an offline demonstration.

## Project Structure

``` text
AI-excel-data-cleaning-assistant/
├── app.py
├── config/
│   └── settings.py
├── modules/
│   ├── file_handler.py
│   ├── type_inference.py
│   ├── value_parsing.py
│   ├── data_profiler.py
│   ├── date_analysis.py
│   ├── category_matching.py
│   ├── issue_detector.py
│   ├── schemas.py
│   ├── ai_engine.py
│   ├── recommendation_validator.py
│   ├── cleaning_engine.py
│   ├── validation_engine.py
│   ├── quality_score.py
│   ├── report_generator.py
│   ├── nl_planner.py
│   ├── templates.py
│   ├── history.py
│   └── pipeline.py
├── utils/
│   ├── session_manager.py
│   ├── loaders.py
│   ├── ui.py
│   ├── charts.py
│   ├── rec_cards.py
│   └── actions.py
├── app_pages/
│   ├── dashboard.py
│   ├── data_preview.py
│   ├── data_quality.py
│   ├── ai_recommendations.py
│   ├── nl_cleaning.py
│   ├── cleaning_workspace.py
│   ├── reports_export.py
│   └── templates_batch.py
├── data/
│   └── sample_files/
├── scripts/
│   └── generate_sample_data.py
├── tests/
├── docs/
│   ├── ARCHITECTURE.md
│   ├── USER_GUIDE.md
│   └── DEPLOYMENT.md
├── Dockerfile
└── requirements.txt
```

### Main Module Responsibilities

  ---------------------------------------------------------------------------
  File or folder                          Purpose
  --------------------------------------- -----------------------------------
  `app.py`                                Starts the application and
                                          configures navigation.

  `config/settings.py`                    Stores upload limits, thresholds,
                                          and application settings.

  `modules/file_handler.py`               Checks uploads, detects CSV
                                          settings, and reads worksheets.

  `modules/type_inference.py`             Identifies likely data types
                                          without changing values.

  `modules/value_parsing.py`              Converts clearly recognisable
                                          formatted numbers into numeric
                                          values.

  `modules/data_profiler.py`              Creates a profile of columns,
                                          values, missing cells, and
                                          duplicates.

  `modules/date_analysis.py`              Identifies date formats and marks
                                          ambiguous or invalid dates.

  `modules/category_matching.py`          Finds similar category names and
                                          suggests standard values.

  `modules/issue_detector.py`             Detects data quality problems and
                                          creates issue details.

  `modules/schemas.py`                    Defines and validates AI analysis
                                          and recommendation structures.

  `modules/ai_engine.py`                  Prepares redacted AI input and
                                          provides AI and offline
                                          recommendation engines.

  `modules/recommendation_validator.py`   Checks recommendations and prepares
                                          previews.

  `modules/cleaning_engine.py`            Applies approved cleaning
                                          operations and records changes.

  `modules/validation_engine.py`          Checks cleaning results and
                                          identifies resolved or remaining
                                          issues.

  `modules/quality_score.py`              Calculates quality scores for each
                                          dimension and the full dataset.

  `modules/report_generator.py`           Creates Excel, CSV, and HTML
                                          reports.

  `modules/nl_planner.py`                 Converts plain-English requests
                                          into predefined cleaning plans.

  `modules/templates.py`                  Saves and loads reusable cleaning
                                          plans.

  `modules/history.py`                    Stores run metadata and saved
                                          templates in SQLite.

  `modules/pipeline.py`                   Runs templates and batch cleaning
                                          workflows.

  `utils/`                                Provides session management,
                                          loading, shared UI, charts, and
                                          common actions.

  `app_pages/`                            Contains the individual Streamlit
                                          pages.

  `scripts/`                              Contains the sample-data generation
                                          script.

  `tests/`                                Contains unit and end-to-end
                                          automated tests.

  `docs/`                                 Contains architecture, user, and
                                          deployment guides.
  ---------------------------------------------------------------------------

## Sample Data

The `data/sample_files/` folder contains synthetic sample data only. All
names and email addresses are fictitious, and sample email addresses use
`example.com`.

### `employees_messy.xlsx` and `employees_messy.csv`

The Excel file contains three worksheets: `Employees`, `Departments`,
and `Notes`.

The employee sample includes: - Missing IDs and missing status values. -
Exact and near-duplicate records. - Department variations such as
`FINANCE`, `Fin.`, and `HR`. - Six date formats, including impossible
dates. - Salaries containing currency symbols, commas, the word `lakh`,
negative values, outliers, and `TBD`. - Extra spaces, invalid email
addresses, and misspelled locations such as `Banglore` and `Hyderbad`.

### `sales_messy.csv`

The sales sample includes: - Different spellings of region names. -
Mixed date formats. - Quantities written as words. - Prices containing
dollar signs. - Boolean variations such as `Yes`, `Y`, `TRUE`, and
`false`. - Duplicate orders.

## Known Limitations

-   **Excel formulas:** Pandas reads formulas as their last saved
    values. Formula expressions are not recalculated by the application.
-   **Workbook formatting:** The exported workbook is newly created.
    Original formatting, colours, merged cells, comments, charts, and
    other worksheets are not preserved.
-   **Selected worksheet:** Only the worksheet selected for cleaning is
    processed.
-   **Password protection:** Password-protected workbooks are not
    supported.
-   **`.xls` files:** These are read using `xlrd`. Saving them as
    `.xlsx` is recommended.
-   **Headers:** The first row of each worksheet is treated as the
    header.
-   **Exact value profiling:** Values are compared as stored. For
    example, `45000` and `45000.0` are treated as different values.
-   **Missing-value rules:** Blank cells and configured placeholder
    values such as `N/A`, `null`, and `-` are treated as missing. The
    full list is in `config/settings.py`.
-   **Decimal commas:** Values such as `3,50 €` are not automatically
    converted because the meaning may be unclear.
-   **Numeric statistics:** Values that cannot be converted
    unambiguously are skipped, and the profile reports how many were
    skipped.
-   **Synonyms:** The offline rule engine cannot identify every synonym,
    such as `HR` and `Human Resources` or `Bombay` and `Mumbai`. AI can
    help identify these relationships. Prefix-based matches such as
    `Fin` and `Finance` have low confidence and always require review.
-   **Fuzzy duplicate checks:** Fuzzy matching compares text columns
    across row pairs and requires numeric and Yes/No values to match
    exactly. It is skipped for datasets above 5,000 rows; normalised
    matching still runs. Thresholds are set in `config/settings.py`.
-   **Outlier detection:** The application uses Tukey's fences with
    `k = 3` to identify far-out values. Columns with 10 or fewer
    distinct numeric values, such as price lists and ratings, are
    skipped.
-   **Live AI verification:** The AI workflow has been tested with a
    fake client, not fully verified against the live OpenAI API or every
    browser. If your account cannot access the configured model, set
    `OPENAI_MODEL` in `.env` to a model available to your account.
-   **External AI processing:** Setting `store=False` prevents the
    OpenAI request from being stored for later retrieval, but the
    request still leaves your computer. Keep redaction enabled for real
    personal data and follow your organisation's data policies.
-   **Date exports:** Standardised dates appear as text in the selected
    format inside the application. In the exported Excel workbook, they
    are real Excel dates with the selected display format.
-   **Formula-injection protection:** Text beginning with `=` is written
    as text in Excel exports. In CSV exports, values beginning with `=`,
    `+`, `@`, or `-` followed by a non-digit are prefixed with an
    apostrophe.
-   **User accounts:** The application does not include user accounts.
    For anything beyond synthetic demonstration data, deploy it
    privately or behind an authentication system.

## Documentation

For additional details, see:

-   [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) --- instructions for
    using the application.
-   [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) --- application
    design and technical decisions.
-   [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) --- deployment options
    and configuration.

## License

This project is licensed under the MIT License. See the
[`LICENSE`](LICENSE) file for details.


