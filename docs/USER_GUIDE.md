# User guide

A walkthrough of every feature using the synthetic sample files in `data/sample_files/`.
Start the app with `streamlit run app.py`, then follow the sections in order.

## 1. Upload and preview

1. On **Home**, drag a file into the uploader, or pick a sample on the right
   and click **Load sample**.
2. Click **Open Data Preview**.
3. For `employees_messy.xlsx`, switch between the *Employees*, *Departments*
   and *Notes* worksheets.
4. Open the **Columns & inferred types** tab. `Annual_Salary` shows as
   *Number (formatted as text)* because it mixes `45000`, `₹50,000` and
   `Rs. 45000`; that is exactly the kind of column the Data Quality page flags.
5. Try uploading a `.pdf`, an empty `.csv` or a renamed text file as `.xlsx`
   to see the friendly error messages.

## 2. Profile the data

1. Load `employees_messy.xlsx` and open **Data Preview → Column profile**. The
   table shows missing %, distinct and repeated values, numeric min/median/mean/max
   and the most frequent values for every column.
2. Under **Inspect one column**, pick `Department`: the chart shows the top
   values, and the panel lists groups such as `Finance · FINANCE · ' Finance'`
   that differ only by case or spacing.
3. Pick `Annual_Salary`: statistics come only from values that convert cleanly
   (`₹50,000` → 50000). Look at the negative values and the huge max; those are
   planted errors that Data Quality flags as issues.
4. Open **Data Quality**: headline metrics, missing-values and distinct-values
   charts, the 6 exact duplicate rows shown side by side with their Excel row
   numbers, formatting hints per column, and an identifier check showing
   `Employee_ID` has gaps and repeats.

## 3. Find the issues

1. Load `employees_messy.xlsx` and open **Data Quality**. About 26 issues are
   listed, sorted by severity, with a chart by category.
2. Filter by **Severity = High**: duplicate employee IDs, exact duplicate rows,
   invalid dates (`31/02/2021`, `00/00/0000`), and salaries like `TBD` or
   `2.5 lakh` that cannot be converted without guessing.
3. Open the **Department** category issue: a mapping table proposes
   `FINANCE → Finance` (case, 95%), `Fin → Finance` (abbreviation, 60%),
   `Sale → Sales` (spelling, 85%). Lower confidence means it needs your judgement.
4. Open the **Joining_Date** mixed-format issue. The detector works out
   day/month order from evidence in each pattern (`26/02/2017` proves the `/`
   dates are day-first). Dates it cannot settle are reported as *ambiguous*
   and are never guessed.
5. Under **Detection settings**, change the key columns and watch the
   duplicate-ID check update.

## 4. Get AI recommendations

**Set up the AI (optional).** Open `.env` and set `OPENAI_API_KEY=sk-...`
(create a key at platform.openai.com → API keys). `OPENAI_MODEL` defaults to
`gpt-6-luna`, OpenAI's cost-efficient model; change it to any model your
account can use. Restart `streamlit run app.py` after editing `.env`.
Without a key the page works in **offline mode**: the same workflow, with
recommendations built by the rule engine.

1. Load `employees_messy.xlsx`, open **AI Recommendations** and click
   **Generate recommendations**. Optionally write instructions first, e.g.
   *"HR employee list from India, salaries in INR, use DD-MM-YYYY"*.
2. Read **What the AI understood**: the probable meaning of each column.
3. Open **Transparency** to see exactly what was sent. Names and emails
   appear as shapes (`Aaaa Aaa`, `aaaa.aaa@aaaaaaa.aaa`), never real values.
4. Review each card: approve, reject, or edit. Category mappings are an
   editable table (untick a row or change the proposed value); case style,
   date format and missing-value strategy have dropdowns.
5. Try **Approve confident (≥90%)**, which only approves high-confidence
   items with no open question.

How safety is enforced:
* The AI must answer in a strict JSON schema (`modules/schemas.py`) whose
  `action` field allows only the 10 predefined operations. There is no field
  for code, and no missing-value strategy that invents data.
* `modules/recommendation_validator.py` then checks every suggestion against
  the data: real columns only, mappings only from values that exist, no
  mapping to blank, no numeric conversion of text columns, and ambiguous
  dates always require your choice. Rejected suggestions are listed with
  reasons. Row counts and previews are computed by Python, never by the AI.

## 5. Clean and validate

1. On **AI Recommendations**, generate recommendations and approve some
   (try **Approve confident (≥90%)**, then approve a few more by hand).
2. Open **Cleaning Workspace**. The execution plan lists the approved steps in
   the order they will run; open a step to preview its before/after rows.
3. Click **Apply approved changes**. You get headline numbers, a validation
   summary (each step is checked independently, plus row count, columns,
   new blanks and data types), and six tabs:
   *Before & after* (side by side per column), *Changed cells* (every cell,
   with its original value), *Transformation log*, *Remaining issues* (with
   the reason each one remains), *Cleaned data* and *Original data*.
4. Change a decision on the AI page and come back: the workspace tells you to
   re-apply. Each run starts from the original, so changes never stack.
5. **Undo all** returns to the original data.

Safety rules the engine follows:
* Only approved steps run. Ambiguous dates without your day/month choice are
  skipped and listed.
* Values that cannot be converted (`TBD`, `31/02/2021`) are left exactly as
  they were, never guessed.
* Flag actions add a column named `Flag: ...` and never change values.
* Rows are removed only by an approved duplicate removal, and only rows that
  were exact copies **in the original upload**. Rows that become identical
  after cleaning (e.g. `ASHA RAO` vs `Asha Rao`) are possible duplicates, so
  they are flagged, not deleted.

## 6. Dashboard and export

1. Load a sample, approve recommendations and apply them (steps 4 and 5).
2. Open **Reports & Export**. You see the quality score before and after,
   eleven headline metrics (records, missing values, duplicates, invalid
   values, inconsistent categories, issues detected/resolved/remaining) and
   charts: score by dimension, affected cells by issue category, and column
   quality.
3. Expand **How the score is calculated** for the formula and what was counted.
4. Download:
   * **Cleaned Excel workbook** with 6 sheets: Cleaned_Data (changed cells
     green, flags amber, standardised dates as real Excel dates),
     Original_Data, Cleaning_Log (every recommendation with approval status),
     Change_Details (every changed cell), Data_Quality_Report, Remaining_Issues.
   * **Cleaned CSV** (UTF-8, opens correctly in Excel).
   * **Quality summary** CSV.
   * **Cleaning report** as a self-contained HTML page (print it to PDF from
     your browser if you need a PDF).

The page also works before cleaning: it then scores and exports the original.

## 7. Plain-English cleaning, templates, batch and history

1. Load `employees_messy.xlsx` and open **Plain-English Cleaning**. Click the
   example request (or type your own), e.g. *"Standardize department names,
   remove exact duplicate records, convert joining dates to DD-MM-YYYY format,
   and flag missing salary values. Do not delete any records."*
2. Click **Interpret request**. Without an API key a deterministic keyword
   planner is used; with a key the AI planner is used. Either way the request
   becomes a list of **predefined operations only**, each checked by the same
   validator as AI recommendations. Anything unsupported is listed, never improvised:
   "fill missing salaries with the average" is refused because it invents data,
   and "do not delete any records" turns off every row-deleting step.
3. Approve the operations and apply them. They join the plan in the Cleaning
   Workspace alongside any AI or rule recommendations.
4. Open **Templates & Batch**:
   * **Save current plan** stores the approved steps as a named template (in
     SQLite) and offers a `.json` download.
   * **Apply a template** checks a saved or uploaded template against the
     current file: steps whose columns or values no longer fit are shown and
     skipped, not forced.
   * **Batch** applies one template to up to 20 files at once and returns a zip
     with a cleaned workbook per file and `batch_summary.csv`. A broken file is
     reported and the rest carry on.
5. The **Home** page now lists recent cleaning runs. History stores only
   metadata (file name, row counts, scores, step counts), never cell values.
   Set `HISTORY_ENABLED=false` in `.env` to switch it off, or
   `HISTORY_DB_PATH` to move the database (default `data/history.db`).

Fuzzy duplicate detection (RapidFuzz across the text columns of each row) has
is part of issue detection (section 3): possible duplicates are only ever flagged.

### How the quality score works

Each dimension is the percentage of cells (or rows) passing its checks:
Completeness (not missing), Uniqueness (no duplicate rows or key values),
Validity (no format problems), Consistency (no spacing/case/category/format
variations) and Accuracy (numeric plausibility: no unexpected negatives or
extreme outliers; blank where no rule applies). The overall score is a
weighted average using `QUALITY_WEIGHTS` in `config/settings.py`
(30/20/25/15/10 by default). Flagged values still count against the score,
because flagging does not fix them. **The score is an indicator, not proof that
the data is factually correct.**

## One-step cleaning, without the web app

Give `clean.py` a file and it saves `<name>_cleaned.xlsx` next to it. The original is never changed, no AI is called
and nothing is sent online.

* **Windows:** double-click `Clean File.bat` and choose a file, or drag files onto it. The first run sets itself up.
* **VS Code:** open `clean.py` and press Run, then choose a file. Run `Clean File.bat` once first and select the
  `.venv` interpreter.
* **Terminal:** `pip install -r requirements-cli.txt`, then `python clean.py sales.xlsx`.

Clear-cut fixes are applied: spaces, categories that differ only by case or punctuation, numbers stored as text,
unambiguous dates and exact duplicate rows. Suspicious values get a `Flag:` column. Doubtful changes are only listed.

| Option | Effect |
|---|---|
| `--fix-likely` | Also apply likely spelling variants and capitalisation fixes |
| `--dates day-first` or `month-first` | How to read dates such as 05/04/2023 |
| `--keep-duplicates` | Do not remove exact duplicate rows |
| `--sheet NAME` | Clean only this worksheet (default: every sheet that has problems) |
