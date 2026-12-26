# Known limitations

What the app does not do, and how it handles cases it cannot decide.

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
