"""Exports: a formatted Excel workbook, CSV files and an HTML cleaning report.

Workbook layout
---------------
Cleaned_Data         final data; changed cells green, flags amber; standardised dates as real Excel dates
Original_Data        the upload exactly as read (values only)
Cleaning_Log         every recommendation: what, where, why, approval status, rows affected
Change_Details       every changed cell: row, column, original value, new value
Data_Quality_Report  scores before/after, per-column scores, validation checks, disclaimer
Remaining_Issues     issues not fully resolved, with the reason

Limitations (also in the README): the workbook is a new file. Formulas in the
upload are exported as their last calculated values, and original cell
formatting, colours, merged cells and charts are not carried over.

Spreadsheet safety: text that starts with '=' is always written as text, so
nothing from an uploaded file can become a live formula. CSV output escapes
values that spreadsheet programs would treat as formulas.
"""

from __future__ import annotations

import html
import io
import re
from datetime import datetime

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from config import settings
from modules.cleaning_engine import DATE_FORMATS, FLAG_PREFIX, CleaningResult
from modules.quality_score import DISCLAIMER, QualityScore, comparison_table
from modules.schemas import SOURCE_LABELS, Recommendation
from modules.validation_engine import ValidationReport

HEADER_FILL = PatternFill("solid", fgColor="4F46E5")
HEADER_FONT = Font(bold=True, color="FFFFFF")
CHANGED_FILL = PatternFill("solid", fgColor="DCFCE7")
FLAG_FILL = PatternFill("solid", fgColor="FEF3C7")
TITLE_FONT = Font(bold=True, size=14)
EXCEL_DATE_FORMATS = {"YYYY-MM-DD": "yyyy-mm-dd", "DD-MM-YYYY": "dd-mm-yyyy", "MM/DD/YYYY": "mm/dd/yyyy",
                      "DD/MM/YYYY": "dd/mm/yyyy", "DD-Mon-YYYY": "dd-mmm-yyyy"}
_CSV_RISKY = re.compile(r"^(?:[=+@\t\r]|-(?![\d.]))")


# ---------------------------------------------------------------------------
# Cell helpers
# ---------------------------------------------------------------------------

def _excel_value(v: object) -> object:
    """Convert pandas/NumPy values into something openpyxl can write."""
    if v is None:
        return None
    if isinstance(v, float) and np.isnan(v):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return None if np.isnan(v) else float(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, pd.Timestamp):
        return None if pd.isna(v) else v.to_pydatetime()
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _set(ws, row: int, col: int, value: object):
    cell = ws.cell(row=row, column=col)
    value = _excel_value(value)
    cell.value = value
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"  # never let uploaded text become a formula
    return cell


def _write_table(ws, df: pd.DataFrame, start_row: int = 1, autofilter: bool = True) -> None:
    for j, name in enumerate(df.columns, start=1):
        cell = _set(ws, start_row, j, str(name))
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for i, row in enumerate(df.itertuples(index=False), start=start_row + 1):
        for j, value in enumerate(row, start=1):
            _set(ws, i, j, value)
    if autofilter and len(df.columns):
        ws.auto_filter.ref = f"A{start_row}:{get_column_letter(len(df.columns))}{start_row + len(df)}"


def _autosize(ws, max_width: int = 50) -> None:
    widths: dict[int, int] = {}
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 300)):
        for cell in row:
            if cell.value is not None:
                widths[cell.column] = max(widths.get(cell.column, 0), len(str(cell.value)))
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = min(max_width, max(10, width + 2))


# ---------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------

LOG_COLUMNS = ["Recommendation", "Column", "Issue type", "Original value / record reference", "New value",
               "Transformation applied", "Parameters", "Approval status", "Rows affected", "Source", "Confidence",
               "Reason", "Notes"]


def _cleaning_log(recs: list[Recommendation], result: CleaningResult | None) -> pd.DataFrame:
    applied = result.log.set_index("Recommendation") if result is not None and not result.log.empty else pd.DataFrame()
    skipped = dict(result.skipped) if result is not None else {}
    rows = []
    for r in recs:
        done = r.id in applied.index if not applied.empty else False
        if done:
            entry = applied.loc[r.id]
            status = "Approved and applied"
            affected = int(entry["Cells changed"] + entry["Rows removed"] + entry["Rows flagged"])
            new_value = entry["Examples"] or (f"flag column '{entry['Flag column']}'" if entry["Flag column"] else "")
            notes = entry["Notes"]
        else:
            status = {"rejected": "Rejected"}.get(r.decision, "Approved, not applied" if r.decision == "approved" else "Not approved")
            affected, new_value, notes = 0, "", skipped.get(r.id, "")
        rows.append({
            "Recommendation": r.id, "Column": r.column or "(whole rows)", "Issue type": r.issue,
            "Original value / record reference": "; ".join(r.examples[:3]),
            "New value": new_value, "Transformation applied": r.action,
            "Parameters": "; ".join(f"{k} → {v}" for k, v in list(r.mapping.items())[:20]) or
                          ", ".join(f"{k}={getattr(r, k)}" for k in ("case_style", "date_format", "date_order",
                                                                    "missing_strategy", "validation_rule") if getattr(r, k)),
            "Approval status": status, "Rows affected": affected, "Source": SOURCE_LABELS[r.source],
            "Confidence": r.confidence, "Reason": r.reason, "Notes": notes,
        })
    return pd.DataFrame(rows, columns=LOG_COLUMNS)


def _cleaned_sheet(ws, cleaned: pd.DataFrame, result: CleaningResult | None, recs: list[Recommendation]) -> None:
    out = cleaned.reset_index(drop=True)
    _write_table(ws, out)
    position = {label: i for i, label in enumerate(cleaned.index)}  # original row label -> sheet row offset
    col_pos = {c: j for j, c in enumerate(out.columns, start=1)}

    # Standardised dates -> real Excel dates with the chosen display format.
    if result is not None:
        for r in recs:
            if r.id in result.applied_ids and r.action == "standardize_date" and r.column in col_pos:
                fmt, xl = DATE_FORMATS[r.date_format or "YYYY-MM-DD"], EXCEL_DATE_FORMATS[r.date_format or "YYYY-MM-DD"]
                j = col_pos[r.column]
                for i, value in enumerate(out[r.column], start=2):
                    if isinstance(value, str):
                        try:
                            parsed = datetime.strptime(value, fmt)
                        except ValueError:
                            continue
                        cell = ws.cell(row=i, column=j)
                        cell.value, cell.number_format = parsed, xl

        # Highlight changed cells.
        for _, ch in result.changes.iterrows():
            label = ch["Row #"] - 2
            if ch["Column"] in col_pos and label in position:
                ws.cell(row=position[label] + 2, column=col_pos[ch["Column"]]).fill = CHANGED_FILL

    for c, j in col_pos.items():
        if c.startswith(FLAG_PREFIX):
            for i, value in enumerate(out[c], start=2):
                if value:
                    ws.cell(row=i, column=j).fill = FLAG_FILL
    ws.freeze_panes = "A2"


def _quality_sheet(ws, before: QualityScore, after: QualityScore | None, report: ValidationReport | None,
                   meta: dict) -> None:
    ws["A1"] = "Data Quality Report"
    ws["A1"].font = TITLE_FONT
    info = [("File", meta.get("file_name")), ("Worksheet", meta.get("sheet_name") or "CSV"),
            ("Generated", meta.get("generated")), ("Rows before → after", meta.get("rows")),
            ("Note", DISCLAIMER)]
    for i, (k, v) in enumerate(info, start=3):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        _set(ws, i, 2, v)
    row = len(info) + 4
    ws.cell(row=row, column=1, value="Scores (0-100)").font = Font(bold=True, size=12)
    table = comparison_table(before, after)
    _write_table(ws, table, start_row=row + 1, autofilter=False)
    row += len(table) + 3
    ws.cell(row=row, column=1, value="Column-level quality" + (" (after cleaning)" if after else "")).font = Font(bold=True, size=12)
    per_col = (after or before).per_column
    _write_table(ws, per_col, start_row=row + 1, autofilter=False)
    row += len(per_col) + 3
    if report is not None:
        ws.cell(row=row, column=1, value="Validation checks").font = Font(bold=True, size=12)
        checks = pd.DataFrame([{"Status": c.status.upper(), "Check": c.name, "Result": c.detail} for c in report.checks])
        _write_table(ws, checks, start_row=row + 1, autofilter=False)
    ws.column_dimensions["A"].width = 28
    for col in "BCDE":
        ws.column_dimensions[col].width = 14
    for col in "FGH":
        ws.column_dimensions[col].width = 45
    ws["B7"].alignment = Alignment(wrap_text=True)


def build_workbook(original: pd.DataFrame, cleaned: pd.DataFrame, recs: list[Recommendation],
                   result: CleaningResult | None, report: ValidationReport | None,
                   before: QualityScore, after: QualityScore | None, meta: dict) -> bytes:
    """Create the full export workbook and return it as bytes."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Cleaned_Data"
    _cleaned_sheet(ws, cleaned, result, recs)
    _autosize(ws)

    ws = wb.create_sheet("Original_Data")
    _write_table(ws, original.reset_index(drop=True))
    ws.freeze_panes = "A2"
    _autosize(ws)

    ws = wb.create_sheet("Cleaning_Log")
    _write_table(ws, _cleaning_log(recs, result))
    ws.freeze_panes = "A2"
    _autosize(ws)

    ws = wb.create_sheet("Change_Details")
    changes = result.changes if result is not None else pd.DataFrame(columns=["Row #", "Column", "Original value", "New value"])
    _write_table(ws, changes)
    ws.freeze_panes = "A2"
    _autosize(ws)

    ws = wb.create_sheet("Data_Quality_Report")
    _quality_sheet(ws, before, after, report, meta)

    ws = wb.create_sheet("Remaining_Issues")
    remaining = report.issue_status[report.issue_status["Status"] != "Resolved"] if report is not None else pd.DataFrame()
    _write_table(ws, remaining if not remaining.empty else pd.DataFrame({"Result": ["No remaining issues."]}))
    ws.freeze_panes = "A2"
    _autosize(ws, 70)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# CSV and HTML
# ---------------------------------------------------------------------------

def csv_safe(value: object) -> object:
    """Prefix text that a spreadsheet would run as a formula (=, +, @, tab, '-' not followed by a digit)."""
    if isinstance(value, str) and _CSV_RISKY.match(value):
        return "'" + value
    return value


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    """UTF-8 with BOM so Excel shows ₹ and accents correctly."""
    return df.map(csv_safe).to_csv(index=False).encode("utf-8-sig")


def quality_summary_csv(before: QualityScore, after: QualityScore | None) -> bytes:
    table = comparison_table(before, after)
    per_col = (after or before).per_column.copy()
    per_col.insert(0, "Dimension", "Column: " + per_col.pop("Column"))
    per_col = per_col.rename(columns={"Column score": "After" if after else "Before"})
    return to_csv_bytes(pd.concat([table, per_col], ignore_index=True))


def _html_table(df: pd.DataFrame) -> str:
    return "<div class='wrap'>" + df.to_html(index=False, escape=True, na_rep="", border=0, classes="t") + "</div>"


def html_report(meta: dict, before: QualityScore, after: QualityScore | None, recs: list[Recommendation],
                result: CleaningResult | None, report: ValidationReport | None) -> bytes:
    """A self-contained, printable cleaning report (open in a browser, print to PDF if needed)."""
    e = html.escape
    log = _cleaning_log(recs, result)
    applied = log[log["Approval status"] == "Approved and applied"]
    remaining = report.issue_status[report.issue_status["Status"] != "Resolved"] if report is not None else pd.DataFrame()
    checks = pd.DataFrame([{"Status": c.status.upper(), "Check": c.name, "Result": c.detail} for c in report.checks]) \
        if report is not None else pd.DataFrame()
    score_line = (f"{before.overall:.1f} → <b>{after.overall:.1f}</b>" if after else f"<b>{before.overall:.1f}</b>")
    sections = [
        f"<h1>Data Cleaning Report</h1><p class='m'>{e(str(meta.get('file_name')))} · "
        f"{e(str(meta.get('sheet_name') or 'CSV'))} · generated {e(str(meta.get('generated')))} · {e(settings.APP_NAME)}</p>",
        f"<div class='cards'><div><span>Quality score</span>{score_line}</div>"
        f"<div><span>Rows</span>{e(str(meta.get('rows')))}</div>"
        f"<div><span>Steps applied</span>{len(applied)}</div>"
        f"<div><span>Issues remaining</span>{len(remaining)}</div></div>",
        f"<h2>Quality scores</h2>{_html_table(comparison_table(before, after).drop(columns=['Before detail', 'After detail'], errors='ignore'))}"
        f"<p class='note'>{e(DISCLAIMER)}</p>",
        f"<h2>Applied transformations</h2>{_html_table(applied[['Recommendation', 'Column', 'Issue type', 'Transformation applied', 'Parameters', 'Rows affected', 'Source', 'New value', 'Notes']])}" if not applied.empty
        else "<h2>Applied transformations</h2><p>None.</p>",
        f"<h2>Validation</h2>{_html_table(checks)}" if not checks.empty else "",
        f"<h2>Remaining issues</h2>{_html_table(remaining)}" if not remaining.empty else "<h2>Remaining issues</h2><p>None.</p>",
        f"<h2>Not applied</h2>{_html_table(log[log['Approval status'] != 'Approved and applied'][['Recommendation', 'Column', 'Issue type', 'Transformation applied', 'Approval status', 'Notes']])}",
    ]
    css = ("body{font-family:Inter,Segoe UI,Arial,sans-serif;color:#0F172A;max-width:1100px;margin:32px auto;padding:0 20px}"
           "h1{margin-bottom:4px}h2{margin-top:32px;border-bottom:1px solid #E2E8F0;padding-bottom:6px}.m,.note{color:#64748B}"
           ".cards{display:flex;gap:12px;margin:20px 0}.cards div{flex:1;border:1px solid #E2E8F0;border-radius:10px;padding:12px}"
           ".cards span{display:block;font-size:12px;color:#64748B;text-transform:uppercase}"
           "table.t{border-collapse:collapse;width:100%;font-size:13px}table.t th{background:#4F46E5;color:#fff;text-align:left;padding:6px}"
           "table.t td{border-bottom:1px solid #E2E8F0;padding:6px;vertical-align:top}.wrap{overflow-x:auto}"
           "@media print{body{margin:0}h2{break-after:avoid}tr{break-inside:avoid}}")
    doc = f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Data Cleaning Report</title><style>{css}</style></head><body>{''.join(sections)}</body></html>"
    return doc.encode("utf-8")
