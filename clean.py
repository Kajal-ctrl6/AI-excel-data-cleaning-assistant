"""One-step cleaning: give it a file, get a cleaned Excel workbook back.

    python clean.py                    choose the file in a window (or press Run in VS Code)
    python clean.py sales.xlsx         clean this file
    python clean.py jan.csv feb.csv    clean several files

The result is saved next to the original as ``<name>_cleaned.xlsx``. The original
file is never changed, and nothing is sent over the internet.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config import settings
from modules import pipeline
from modules.file_handler import FileHandlingError, inspect_file, read_table


def choose_files() -> list[str]:
    """Ask for files with a normal 'Open' window; fall back to typing a path."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        patterns = " ".join(f"*{ext}" for ext in settings.SUPPORTED_EXTENSIONS)
        chosen = filedialog.askopenfilenames(title="Choose the Excel or CSV file to clean",
                                             filetypes=[("Excel and CSV files", patterns)])
        root.destroy()
        return list(chosen)
    except Exception:  # no tkinter or no screen
        typed = input("Path of the Excel or CSV file to clean: ").strip().strip("\"'")
        return [typed] if typed else []


def free_path(path: Path) -> Path:
    """Never overwrite an earlier result: report_cleaned.xlsx, report_cleaned_2.xlsx, ..."""
    candidate, n = path, 2
    while candidate.exists():
        candidate, n = path.with_name(f"{path.stem}_{n}{path.suffix}"), n + 1
    return candidate


def print_summary(out: pipeline.PipelineOutcome, saved: Path) -> None:
    print(f"  Rows: {out.rows_before:,} -> {out.rows_after:,}   "
          f"Quality score: {out.score_before:.1f} -> {out.score_after:.1f}")
    for step in out.log.to_dict("records"):
        done = [f"{step[key]:,} {text}" for key, text in (("Cells changed", "cell(s) fixed"),
                ("Rows removed", "row(s) removed"), ("Rows flagged", "row(s) flagged")) if step[key]]
        if done:
            print(f"  - {step['Column']}: {step['Issue']}: {', '.join(done)}")
    if out.to_review:
        print("  Not changed, please check these yourself:")
        for rec in out.to_review:
            examples = "; ".join(rec.examples[:3])
            print(f"  ? {rec.column or 'whole rows'}: {rec.issue}" + (f" (e.g. {examples})" if examples else ""))
            if rec.action == "standardize_date" and rec.needs_human_input:
                print("    Run again with --dates day-first or --dates month-first to convert them.")
        if any(rec.action != "standardize_date" for rec in out.to_review):
            print("    If the examples look right, run again with --fix-likely to apply them.")
    print(f"  Saved: {saved}")


def clean_file(path: Path, sheet: str | None, date_order: str | None, keep_duplicates: bool,
               fix_likely: bool) -> bool:
    """Clean every worksheet of one file (or just ``sheet``). Returns True if all of them worked."""
    print(f"\n{path.name}")
    try:
        data = path.read_bytes()
        info = inspect_file(path.name, data)
    except (OSError, FileHandlingError) as exc:
        print(f"  Could not clean this file: {exc}")
        return False
    sheets = [sheet] if sheet and info.sheet_names else (info.sheet_names or [None])
    all_ok, handled = True, False
    for name in sheets:
        if len(sheets) > 1:
            print(f" Worksheet '{name}'")
        try:
            table = read_table(path.name, data, name)
        except FileHandlingError as exc:
            print(f"  Skipped: {exc}")
            all_ok = all_ok and len(sheets) > 1  # blank extra worksheets are normal
            continue
        try:
            out = pipeline.run_auto_on_table(table.df, path.name, name, date_order, not keep_duplicates, fix_likely)
            if len(sheets) > 1 and not out.issues_detected:
                print("  Already clean, so no file was made for it.")
                handled = True
                continue
            suffix = "" if len(sheets) == 1 else "_" + "".join(c if c not in '<>"|' else "_" for c in name)
            target = free_path(path.with_name(f"{path.stem}{suffix}_cleaned.xlsx"))
            target.write_bytes(out.workbook)
        except Exception as exc:  # one bad sheet or file must not stop the others
            print(f"  Could not clean this data: {exc}")
            all_ok = False
            continue
        handled = True
        for warning in table.warnings:
            print(f"  Note: {warning}")
        print_summary(out, target)
    return all_ok and handled


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clean Excel or CSV files in one step.")
    parser.add_argument("files", nargs="*", help="files to clean; leave out to choose in a window")
    parser.add_argument("--sheet", help="clean only this worksheet (default: all of them)")
    parser.add_argument("--dates", choices=["day-first", "month-first"],
                        help="how to read dates that could be either, such as 05/04/2023")
    parser.add_argument("--keep-duplicates", action="store_true", help="do not remove exact duplicate rows")
    parser.add_argument("--fix-likely", action="store_true",
                        help="also apply likely fixes (spelling variants, capitalisation) instead of only listing them")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # old Windows consoles cannot print ₹ and similar
    files = args.files or choose_files()
    if not files:
        print("No file chosen.")
        return 1
    date_order = args.dates.replace("-", "_") if args.dates else None
    results = [clean_file(Path(f), args.sheet, date_order, args.keep_duplicates, args.fix_likely) for f in files]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
