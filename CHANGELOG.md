# Changelog

## Unreleased
* One-step cleaning: `python clean.py yourfile.xlsx` (or drop a file on `Clean File.bat` on Windows) saves a cleaned
  workbook next to the original. Clear-cut fixes are applied; doubtful ones are listed and left alone.
* Fixed: a column whose slash dates were all ambiguous lost its day/month question instead of asking it.

## 1.0.0 (Phase 8): ready to ship
* End-to-end app tests with Streamlit's `AppTest` (every page, the full workflow, and the "do not delete" rule).
* Edge-case review: empty, header-only, one-cell, duplicate-header, semicolon, non-Latin, 120-column and 20,000-row files.
* Fixed: `3,50 €` (a European decimal comma) was read as 350. Ambiguous separators are now left for a human.
* Fixed: rows of plain numbers or dates could be flagged as fuzzy duplicates. Fuzzy matching now compares text
  columns only and requires number and Yes/No columns to agree exactly.
* Keys from Streamlit secrets (Community Cloud) are picked up automatically.
* GitHub Actions test workflow, Dockerfile, MIT licence, deployment guide.

## 0.7.0 (Phase 7): advanced features
Plain-English cleaning requests mapped to predefined operations, reusable templates, batch cleaning of up to
20 files, SQLite history of runs (metadata only).

## 0.6.0 (Phase 6): dashboard and export
Five-dimension quality score, before/after dashboard, 6-sheet Excel export, CSV with formula-injection protection,
HTML report.

## 0.5.0 (Phase 5): cleaning and validation
One function per predefined action, replay from the original, change and transformation logs, validation engine,
undo.

## 0.4.0 (Phase 4): AI recommendations
Strict structured output, shape redaction of personal data, offline rule-based provider, recommendation
validator, approve/reject/edit.

## 0.3.0 (Phase 3): issue detection
Rules A–G, date order from evidence (never guessed), category matching.

## 0.2.0 (Phase 2): profiling
Dataset and column profiles, safe number parsing, charts.

## 0.1.0 (Phase 1): basic app
Upload, sheet selection, preview, type inference, synthetic samples.
